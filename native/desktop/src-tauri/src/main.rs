// Prevents an extra console window on Windows in release builds
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::TcpListener;
use std::path::PathBuf;
use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};

fn main() {
    // find a free port before starting the window: the console prints its own
    // URL but the window must know it synchronously. The listener is listening
    // from here on, and it is kept: dropping it before the server binds again
    // is a TOCTOU race that can lose the port to another process, and the
    // window's first request waits in it until serve_bound answers.
    let listener = TcpListener::bind("127.0.0.1:0").expect("bind ephemeral port");
    let port = listener.local_addr().expect("local addr").port();

    tauri::Builder::default()
        .setup(move |app| {
            let beside_exe = std::env::current_exe()
                .ok()
                .and_then(|exe| exe.parent().map(|p| p.to_path_buf()))
                .unwrap_or_else(|| PathBuf::from("."))
                .join("loci-demo-notes");
            let data_dir = || {
                app.path()
                    .app_data_dir()
                    .map(|p| p.join("loci-demo-notes"))
                    .map_err(std::io::Error::other)
            };
            // Never modify a signed macOS application bundle. A replacement
            // also removes files written inside it by earlier versions.
            #[cfg(target_os = "macos")]
            let root = mac_corpus(&beside_exe, data_dir()?)?;
            #[cfg(not(target_os = "macos"))]
            let root = loci_cli::console::corpus_root(beside_exe, || {
                let dir = data_dir()?;
                std::fs::create_dir_all(&dir)?;
                Ok(dir)
            })?;

            std::thread::spawn(move || {
                let cfg = loci_core::config::Config::default();
                if let Err(e) = loci_cli::console::serve_bound(root, listener, cfg, true) {
                    eprintln!("loci: the console could not start: {e:#}");
                }
            });

            let url = format!("http://127.0.0.1:{port}/ui");
            WebviewWindowBuilder::new(
                app,
                "main",
                WebviewUrl::External(url.parse().expect("valid url")),
            )
            .title("loci")
            .inner_size(1180.0, 780.0)
            .min_inner_size(860.0, 560.0)
            .build()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

#[cfg(target_os = "macos")]
fn mac_corpus(legacy: &std::path::Path, dest: PathBuf) -> std::io::Result<PathBuf> {
    use std::fs;
    use std::path::Path;

    fn copy_notes(from: &Path, to: &Path) -> std::io::Result<()> {
        fs::create_dir(to)?;
        for entry in fs::read_dir(from)? {
            let entry = entry?;
            let kind = entry.file_type()?;
            let target = to.join(entry.file_name());
            if kind.is_dir() {
                copy_notes(&entry.path(), &target)?;
            } else if kind.is_file() && !entry.file_name().to_string_lossy().starts_with(".index.db") {
                fs::copy(entry.path(), target)?;
            }
        }
        Ok(())
    }

    if !dest.try_exists()? && legacy.is_dir() && !legacy.is_symlink() {
        fs::create_dir_all(dest.parent().expect("application data directory"))?;
        let stage = dest.with_extension(format!("import-{}", std::process::id()));
        copy_notes(legacy, &stage)?;
        // The console rebuilds its index using the new absolute paths.
        fs::rename(stage, &dest)?;
    }
    fs::create_dir_all(&dest)?;
    Ok(dest)
}

#[cfg(all(test, target_os = "macos"))]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn legacy_notes_are_copied_once_without_index_or_links() {
        let root = std::env::temp_dir().join(format!("loci-migration-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let old = root.join("legacy");
        let new = root.join("data/notes");
        fs::create_dir_all(old.join("memories")).unwrap();
        fs::write(old.join("memories/a.md"), "old").unwrap();
        fs::write(old.join(".index.db-wal"), "cache").unwrap();
        std::os::unix::fs::symlink(&root, old.join("cycle")).unwrap();
        mac_corpus(&old, new.clone()).unwrap();
        assert_eq!(fs::read_to_string(new.join("memories/a.md")).unwrap(), "old");
        assert!(!new.join(".index.db-wal").exists());
        assert!(!new.join("cycle").exists());
        fs::write(new.join("memories/a.md"), "edited").unwrap();
        mac_corpus(&old, new.clone()).unwrap();
        assert_eq!(fs::read_to_string(new.join("memories/a.md")).unwrap(), "edited");
        assert_eq!(fs::read_to_string(old.join("memories/a.md")).unwrap(), "old");
        fs::remove_dir_all(root).unwrap();
    }
}
