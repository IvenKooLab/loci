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
            // The demo notes go beside the executable, not in the caller's
            // cwd: launching the .app from Finder/Dock gives an arbitrary cwd
            // (often /). Packaged, that directory is read-only as often as
            // not — an installer's Program Files, a mounted AppImage, the
            // place macOS moves a downloaded app to before launching it — and
            // the server then started not at all. The application's own data
            // directory is the second choice.
            let beside_exe = std::env::current_exe()
                .ok()
                .and_then(|exe| exe.parent().map(|p| p.to_path_buf()))
                .unwrap_or_else(|| PathBuf::from("."))
                .join("loci-demo-notes");
            let root =
                loci_cli::console::corpus_root(beside_exe.clone(), || {
                    let own = app
                        .path()
                        .app_data_dir()
                        .map_err(|e| std::io::Error::other(format!("application data directory: {e}")))?
                        .join("loci-demo-notes");
                    std::fs::create_dir_all(&own)
                        .map_err(|e| std::io::Error::other(format!("make {}: {e}", own.display())))?;
                    Ok(own)
                })
                .map_err(|e| format!("corpus directory: {e}"))?;
            if root != beside_exe {
                eprintln!(
                    "loci: the corpus cannot go beside the executable — it is kept in {}",
                    root.display()
                );
            }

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
