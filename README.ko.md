<p align="center">
  <img src="docs/assets/loci-banner.svg" alt="loci — shared memory for your AI tools" width="100%">
</p>

<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a>
</p>

<p align="center">
  <a href="https://github.com/IvenKooLab/loci/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/IvenKooLab/loci/ci.yml?branch=main&amp;label=CI" alt="CI"></a>
  <a href="https://pypi.org/project/loci-rag/"><img src="https://img.shields.io/pypi/v/loci-rag?color=367d65" alt="PyPI"></a>
  <img src="https://img.shields.io/badge/MCP-server-367d65" alt="MCP server">
  <img src="https://img.shields.io/badge/Python-3.11%2B-367d65" alt="Python 3.11+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-367d65" alt="MIT license"></a>
</p>

**흩어진 노트, 프로젝트 문서, Agent의 기억을 검색하고 질문하며 출처까지 확인할 수 있는 지식 베이스로 만드세요. 터미널, 브라우저, MCP 클라이언트에서 사용할 수 있습니다.**

loci는 벡터 검색과 BM25를 결합하고 답변에 `파일 > 섹션` 인용을 붙입니다. 파일과 인덱스는 로컬에 저장됩니다. 임베딩과 채팅 요청은 설정한 서비스로 전송되며, 로컬 모델로 전체 과정을 오프라인에서 실행할 수도 있습니다.

**MCP가 핵심입니다.** `loci-mcp`를 Claude Desktop, Cursor, Cline 등 MCP 호스트에 등록하면 어시스턴트가 지식 베이스 전체를 도구로 사용합니다. Web 콘솔과 데스크톱 셸은 같은 인덱스의 다른 프런트엔드일 뿐, 꼭 필요하지는 않습니다.

[빠른 시작](#빠른-시작) · [Web 콘솔](#web-콘솔) · [AI 도구 연결](#ai-도구-연결) · [상세 가이드 · 영어](docs/guide.en.md)

![loci 콘솔과 기억 파일 미리보기](docs/assets/console-demo-light.png)

*실제 UI에 가상의 데모 데이터를 넣어 촬영했습니다. 개인 지식 베이스, 계정, API 키에는 연결하지 않았으며 통계는 예시 값입니다.*

<details>
<summary>어두운 테마 미리보기</summary>

![loci console — dark theme, fictional demo data](docs/assets/console-demo-dark.png)

</details>


## 무엇을 어디에 둘까

세 종류의 "기억"은 실패 방식이 다릅니다. 섞어 쓰는 것이 가장 흔한 오용입니다.

| 종류 | 저장 위치 | 가져오는 방식 | 적합 | 부적합 |
|---|---|---|---|---|
| 자유 텍스트 지식 | 메모리 노트(`brain_remember`) | 하이브리드 검색 | "X에 대해 무엇을 아는가" | 작업을 정확히 재개하기 |
| 구조화 상태 | `state/<type>/<key>.json` (`brain_state_save`) | 키로 정확히 조회, 랭킹 없음 | 작업 스냅샷, 엔티티 기록, 세션을 넘겨 남길 값 | 대충 찾고 싶은 산문 |
| 실시간 대화 슬롯 | 호스트 Agent의 세션 | 호스트 자체 컨텍스트 | 이번 턴의 변수 | 세션을 넘겨 남기고 싶은 것 |

판단 기준: 검색이 "비슷하지만 틀린" 레코드를 반환하는 것이 버그라면 그것은 상태입니다. 키를 붙여 `brain_state_get type=task key=8f3c` 로 정확히 가져오세요. 매 턴 바뀌는 슬롯을 벡터 DB에 넣지 마십시오. 상태 레코드는 손으로 편집 가능한 평범한 JSON이며 **의도적으로** 벡터 인덱스에 넣지 않습니다. 빠진 것이 아니라 경계입니다.

## 메모리 건강도

검색이나 답변이 메모리 노트를 사용할 때마다 원장(인스턴스 디렉터리의 `citations.jsonl`)에 한 줄 기록됩니다. `loci memory-health` 는 여기에 피드백(`loci feedback bad` — bad 평가는 해당 청크를 이후 검색에서 가라앉힙니다)과 경과 일수를 합쳐 `corrected`(사용 후 bad 평가)와 `never-cited`(오래됐고 인용된 적 없음)를 검토 후보로 표시합니다. 근거를 가지고 `brain_forget` 하기 위한 것입니다. loci 는 도구 호출만 볼 수 있고 대화는 볼 수 없으므로, 정정 신호는 명시적 피드백을 통해서만 전달됩니다. 보고서가 검색 동작을 몰래 바꾸지는 않습니다.

## 무엇을 할 수 있나요?

| 필요한 작업 | loci의 기능 |
|---|---|
| 예전에 내린 결정 찾기 | 디렉터리를 가로지르는 하이브리드 검색과 태그·경로·날짜 필터 |
| 답변의 근거 확인하기 | 섹션별 출처 인용과 선택적인 주장별 검증 |
| AI 도구를 바꿔도 맥락 유지하기 | MCP로 같은 인스턴스를 공유하고 장기 기억을 Markdown으로 저장 |
| 각 Agent의 기억 살펴보기 | harness 자동 탐색, 파일 보기, 통계와 요약 |
| 화면에서 지식 베이스 관리하기 | 검색, 질문, 기억 편집, 인덱스 갱신과 감사 로그 |

Markdown, 텍스트, HTML, org-mode, 채팅 내보내기를 기본 지원합니다. PDF, Word, OCR은 선택 확장으로 제공됩니다. 기존 편집기나 Obsidian 저장소를 그대로 사용할 수 있습니다.

## 빠른 시작

### 먼저 아무 설정 없이 실행해 보기

```bash
pip install loci-rag
loci demo
```

`loci demo`는 가상의 노트 6개를 `./loci-demo-notes`로 복사하고, 청크로 나눈 뒤 예제 질문 세 개에 답합니다. 인용은 `파일 > 섹션`까지 붙습니다. `config.toml`, API 키, 네트워크가 모두 필요 없습니다. 키워드 검색(BM25, 하이브리드 검색에서 벡터 결과와 융합되는 쪽의 랭킹)만 사용하지만, 그게 핵심입니다. 키를 넘기기 전에 일단 돌아가는 것을 보여주는 것. 나중에 `[embed]`를 추가하면 같은 인덱스가 하이브리드가 됩니다.

### 내 노트 색인하기

**Python 3.11+**가 필요합니다. 설정 예제가 포함된 소스로 시작하려면:

```bash
git clone https://github.com/IvenKooLab/loci.git
cd loci
python -m pip install -e .
cp config.example.toml config.toml
```

`config.toml`의 `[llm]`, `[embed]`를 설정하고 `[[sources]].path`를 노트 디렉터리로 바꾸세요. 임베딩 서비스는 `/embeddings`를 지원해야 합니다. 채팅과 임베딩에 서로 다른 공급자를 사용할 수 있습니다.

```bash
loci ingest
loci search "배포 결정"
loci ask "배포 방식을 어떻게 결정했으며 이유는 무엇인가요?"
```

설정이 이미 있다면 `python -m pip install loci-rag`로 설치하고 `LOCI_HOME`에 인스턴스 디렉터리를 지정하세요. PDF·Word 지원: `python -m pip install 'loci-rag[pdf,docx]'`.

> 키는 `BRAIN_LLM_API_KEY`, `BRAIN_EMBED_API_KEY`로도 전달할 수 있습니다. 임베딩 모델을 바꾼 뒤에는 `loci ingest --force`로 인덱스를 다시 만드세요.

## Web 콘솔

```bash
loci serve-http
```

**[127.0.0.1:8765/ui](http://127.0.0.1:8765/ui)**를 여세요. UI는 영어·중국어 간체 및 밝은·어두운 테마 전환을 지원하며 별도의 프런트엔드 빌드가 필요하지 않습니다.

기본적으로 루프백 주소의 익명 연결에는 관리자 권한이 부여됩니다(단, 요청이 콘솔 자신의 오리진 ― `127.0.0.1` / `localhost` / `[::1]` ― 을 향하고 쓰기는 같은 Origin에서 와야 하므로, 다른 사이트의 페이지가 브라우저를 통해 여기에 쓸 수는 없습니다). 리버스 프록시나 SSH 터널을 사용한다면 `[http] local_admin = false`와 역할별 토큰을 설정하세요. [접근 제어 · 영어](docs/guide.en.md#web-console).

DeepSeek Harness에서는 [loci-dsh](https://github.com/IvenKooLab/loci-dsh)를 통해 같은 HTTP 백엔드의 검색, 질문, 기억 저장 기능을 워크벤치에서 사용할 수 있습니다.

## AI 도구 연결

MCP 클라이언트들이 **같은 `LOCI_HOME`**을 가리키면 설정, 인덱스, 기억을 공유합니다.

```json
{
  "mcpServers": {
    "loci": {
      "command": "loci-mcp",
      "env": { "LOCI_HOME": "/absolute/path/to/your/loci-instance" }
    }
  }
}
```

인스턴스 디렉터리에 `config.toml`이 있어야 합니다. 클라이언트가 `loci-mcp`를 찾지 못하면 실행 파일의 절대 경로를 지정하세요.

| MCP 도구 | 용도 |
|---|---|
| `brain_search` · `brain_ask` | 검색과 출처가 있는 답변 |
| `brain_remember` · `brain_forget` | 장기 기억 저장 및 철회 |
| `brain_links` · `brain_graph` | 노트 링크와 지식 관계 탐색 |
| `brain_wiki` · `brain_harness` | 지식 정리와 Agent 기억 관리 |
| `brain_stats` · `brain_ingest` | 인덱스 확인과 갱신 |

![loci-mcp — real JSON-RPC session](docs/assets/mcp-tools.png)

*실제 `loci-mcp` 출력: `initialize`, `tools/list`, `prompts/list`.*

### 네이티브 빌드(Rust)

같은 검색 파이프라인과 같은 MCP 표면을 Python 런타임 없이 — 단일 바이너리,
인덱스는 데이터베이스 디렉터리가 아니라 SQLite 파일 하나:

```bash
cargo build --release -p loci-cli     # native/ 안에서
./target/release/loci-mcp --config ~/.loci/config.toml
```

상태: 코어와 MCP 완료, 패키징과 데스크톱 셸 진행 중. 이식 범위와 동작을 고정하는 테스트는 [`native/`](native/) 참고.
**두 빌드의 인덱스는 공유되지 않습니다** — 네이티브 빌드는 ChromaDB 인덱스를 읽지 않습니다.

## 일상적인 사용 흐름

```bash
loci watch
loci remember "데모에는 스테이징 환경 사용" --title "데모 환경 결정"
loci search "데모 환경" --tag memory
loci ask "데모를 준비할 때 무엇을 확인해야 하나요?" --verify
loci harness
loci forget "데모 환경"
```

변경된 파일을 증분 색인하며 기억은 읽기 쉬운 Markdown으로 유지됩니다. 여러 기기에서는 원본 파일과 기억을 동기화하고 인덱스는 각 기기에서 다시 만드세요. 키는 저장소에 넣지 마세요.

## 문서

[사용 가이드 · 영어](docs/guide.en.md) · [설정 예제](config.example.toml) · [아키텍처](docs/ARCHITECTURE.md) · [변경 기록](CHANGELOG.md) · [로드맵](docs/roadmap.md) · [기여 안내](CONTRIBUTING.md)

런타임에는 OpenAI 호환 SDK와 ChromaDB를 사용하며 LangChain이나 LlamaIndex에 의존하지 않습니다. 테스트는 API 키 없이 오프라인으로 실행할 수 있습니다.

```bash
python -m pip install -e '.[dev,pdf]'
pytest
```

[GitHub](https://github.com/IvenKooLab/loci) · [MIT](LICENSE)
