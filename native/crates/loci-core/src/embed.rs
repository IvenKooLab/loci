//! Embeddings from any OpenAI-compatible endpoint. Batched, with a hard cap on
//! per-request items so a large ingest does not exceed provider limits.

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone)]
pub struct EmbedConfig {
    pub base_url: String,
    pub api_key: String,
    pub model: String,
    pub batch: usize,
}

impl Default for EmbedConfig {
    fn default() -> Self {
        Self {
            base_url: "https://api.openai.com/v1".into(),
            api_key: String::new(),
            model: "text-embedding-3-small".into(),
            batch: 16,
        }
    }
}

#[derive(Serialize)]
struct EmbedRequest<'a> {
    model: &'a str,
    input: &'a [String],
}

#[derive(Deserialize)]
struct EmbedResponse {
    data: Vec<EmbedDatum>,
}

#[derive(Deserialize)]
struct EmbedDatum {
    /// The position of the input this vector is for. Some endpoints answer
    /// out of order; an endpoint that names none is taken in its own order.
    #[serde(default)]
    index: Option<usize>,
    embedding: Vec<f32>,
}

/// The endpoint's vectors in the order the inputs were asked for.
///
/// Some OpenAI-compatible endpoints answer with `data` out of order, and the
/// vectors used to be taken as they came — landing on the wrong chunks,
/// silently, index-wide. Too few came back just as quietly and left the
/// rest empty, and a zero vector matches nothing.
fn in_asked_order(data: Vec<EmbedDatum>, asked: usize) -> Result<Vec<Vec<f32>>> {
    if data.len() != asked {
        anyhow::bail!("embedding endpoint returned {} vectors for {} inputs", data.len(), asked);
    }
    if data.iter().all(|d| d.index.is_none()) {
        return Ok(data.into_iter().map(|d| d.embedding).collect());
    }
    let mut slots: Vec<Option<Vec<f32>>> = vec![None; asked];
    for EmbedDatum { index, embedding } in data {
        let Some(i) = index else {
            anyhow::bail!("embedding endpoint named an index for some vectors and not others");
        };
        let Some(slot) = slots.get_mut(i) else {
            anyhow::bail!("embedding endpoint returned bad index {i} for {asked} inputs");
        };
        if slot.replace(embedding).is_some() {
            anyhow::bail!("embedding endpoint returned index {i} twice for {asked} inputs");
        }
    }
    Ok(slots.into_iter().map(|s| s.expect("every index was named once")).collect())
}

pub trait Embedder: Send + Sync {
    fn embed(&self, texts: &[String]) -> Result<Vec<Vec<f32>>>;
    fn model(&self) -> &str;
}

pub struct HttpEmbedder {
    cfg: EmbedConfig,
    client: reqwest::blocking::Client,
}

impl HttpEmbedder {
    pub fn new(cfg: EmbedConfig) -> Result<Self> {
        let client = reqwest::blocking::Client::builder()
            .timeout(std::time::Duration::from_secs(60))
            .build()
            .context("build http client")?;
        Ok(Self { cfg, client })
    }

    fn endpoint(&self) -> String {
        format!("{}/embeddings", self.cfg.base_url.trim_end_matches('/'))
    }
}

impl Embedder for HttpEmbedder {
    fn embed(&self, texts: &[String]) -> Result<Vec<Vec<f32>>> {
        let mut out = Vec::with_capacity(texts.len());
        for part in texts.chunks(self.cfg.batch.max(1)) {
            // newlines collapse and long strings shrink: providers reject both
            let input: Vec<String> = part
                .iter()
                .map(|t| t.replace('\n', " ").chars().take(4000).collect())
                .collect();
            let resp = self
                .client
                .post(self.endpoint())
                .bearer_auth(&self.cfg.api_key)
                .json(&EmbedRequest { model: &self.cfg.model, input: &input })
                .send()
                .context("embedding request")?
                .error_for_status()
                .context("embedding endpoint rejected the request")?
                .json::<EmbedResponse>()
                .context("parse embedding response")?;
            out.extend(in_asked_order(resp.data, input.len())?);
        }
        Ok(out)
    }

    fn model(&self) -> &str {
        &self.cfg.model
    }
}

/// Deterministic offline embedder: token-hash bag of words, L2-normalized.
/// Used by `loci demo` and the test suite, never for a real index.
pub struct HashEmbedder {
    pub dim: usize,
    pub model: String,
}

impl Default for HashEmbedder {
    fn default() -> Self {
        Self { dim: 64, model: "hash-64".into() }
    }
}

impl Embedder for HashEmbedder {
    fn embed(&self, texts: &[String]) -> Result<Vec<Vec<f32>>> {
        let mut out = Vec::with_capacity(texts.len());
        for text in texts {
            let mut v = vec![0.0f32; self.dim];
            for tok in text.to_lowercase().split_whitespace() {
                let mut h: u64 = 0xcbf29ce484222325;
                for b in tok.as_bytes() {
                    h ^= *b as u64;
                    h = h.wrapping_mul(0x100000001b3);
                }
                v[(h as usize) % self.dim] += 1.0;
            }
            let norm = v.iter().map(|x| x * x).sum::<f32>().sqrt();
            if norm > 0.0 {
                for x in v.iter_mut() {
                    *x /= norm;
                }
            }
            out.push(v);
        }
        Ok(out)
    }

    fn model(&self) -> &str {
        &self.model
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hash_embedder_is_deterministic_and_normalized() {
        let e = HashEmbedder::default();
        let a = e.embed(&["hello world".into()]).unwrap();
        let b = e.embed(&["hello world".into()]).unwrap();
        assert_eq!(a, b);
        let norm: f32 = a[0].iter().map(|x| x * x).sum::<f32>().sqrt();
        assert!((norm - 1.0).abs() < 1e-5);
    }

    #[test]
    fn hash_embedder_separates_unrelated_text() {
        let e = HashEmbedder::default();
        let v = e.embed(&["alpha beta".to_string(), "zzz unrelated".to_string()]).unwrap();
        let dot: f32 = v[0].iter().zip(&v[1]).map(|(a, b)| a * b).sum();
        assert!(dot.abs() < 0.5, "dot={dot}");
    }

    /// An OpenAI-compatible endpoint that answers every request with `body`.
    /// Returns its base URL.
    fn endpoint_returning(body: &'static str) -> String {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let base = format!("http://127.0.0.1:{}/v1", listener.local_addr().unwrap().port());
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                let mut stream = stream.unwrap();
                let mut buf = [0u8; 8192];
                let mut seen = 0;
                while !buf[..seen].windows(4).any(|w| w == b"\r\n\r\n") && seen < buf.len() {
                    match stream.read(&mut buf[seen..]) {
                        Ok(0) | Err(_) => break,
                        Ok(n) => seen += n,
                    }
                }
                let head = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    body.len()
                );
                let _ = stream.write_all(head.as_bytes());
                let _ = stream.write_all(body.as_bytes());
            }
        });
        base
    }

    fn embedder_at(base: String) -> HttpEmbedder {
        HttpEmbedder::new(EmbedConfig {
            base_url: base,
            api_key: "k".into(),
            model: "m".into(),
            batch: 16,
        }).unwrap()
    }

    #[test]
    fn vectors_are_put_back_in_the_order_they_were_asked_for() {
        // Some OpenAI-compatible endpoints answer with `data` out of order.
        // The vectors were taken as they came and landed on the wrong
        // chunks — silently, index-wide. The Python build reassembles by
        // `index` ("reproduced with a shuffled mock"); this one did not.
        let base = endpoint_returning(
            r#"{"data":[{"index":1,"embedding":[0.0,1.0]},{"index":0,"embedding":[1.0,0.0]}]}"#);
        let e = embedder_at(base);
        let v = e.embed(&["first".to_string(), "second".to_string()]).unwrap();
        assert_eq!(v[0], vec![1.0, 0.0], "the vector of input 0");
        assert_eq!(v[1], vec![0.0, 1.0], "the vector of input 1");
    }

    #[test]
    fn an_answer_that_does_not_line_up_with_the_request_is_refused() {
        // Too few vectors left the rest silently empty (a zero vector matches
        // nothing); a repeated or unknown index is not an answer to anything.
        for body in [
            r#"{"data":[{"index":0,"embedding":[1.0,0.0]}]}"#,
            r#"{"data":[{"index":0,"embedding":[1.0,0.0]},{"index":0,"embedding":[0.0,1.0]}]}"#,
            r#"{"data":[{"index":0,"embedding":[1.0,0.0]},{"index":5,"embedding":[0.0,1.0]}]}"#,
            r#"{"data":[{"index":0,"embedding":[1.0,0.0]},{"embedding":[0.0,1.0]}]}"#,
        ] {
            let e = embedder_at(endpoint_returning(body));
            let out = e.embed(&["first".to_string(), "second".to_string()]);
            assert!(out.is_err(), "{body}: {out:?}");
        }
        // an endpoint that names no indices is taken in its own order
        let e = embedder_at(endpoint_returning(
            r#"{"data":[{"embedding":[1.0,0.0]},{"embedding":[0.0,1.0]}]}"#));
        assert_eq!(e.embed(&["first".to_string(), "second".to_string()]).unwrap().len(), 2);
    }
}
