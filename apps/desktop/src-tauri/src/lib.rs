//! Clipper desktop shell.
//!
//! On startup it launches the Python clipping engine (`engine/neon/app.py`)
//! as a sidecar on http://127.0.0.1:8770 and shows a loading page
//! (`apps/desktop/src/index.html`) that polls the engine's /healthz endpoint
//! and then hands the window over to the real one-card UI at /simple.
//! Closing the window kills the engine child process.

use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;

use tauri::Manager;

/// The spawned engine process, killed when the app exits.
struct EngineChild(Mutex<Option<Child>>);

/// Engine directory bundled as an app resource (release builds).
fn bundled_engine_dir(handle: &tauri::AppHandle) -> Option<PathBuf> {
    let res = handle.path().resource_dir().ok()?;
    let dir = res.join("engine").join("neon");
    if dir.join("app.py").exists() {
        Some(dir)
    } else {
        None
    }
}

/// Engine directory in a repo checkout (dev builds): `<repo>/engine/neon`,
/// relative to this crate's manifest dir (`apps/desktop/src-tauri`).
fn dev_engine_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .join("engine")
        .join("neon")
}

/// The engine's private venv interpreter when present, else `python` on PATH.
/// (M3 replaces this with a fully embedded Python so end users need none.)
fn engine_python(engine: &PathBuf) -> PathBuf {
    let venv = engine.join(".venv").join("Scripts").join("python.exe");
    if venv.exists() {
        venv
    } else {
        PathBuf::from("python")
    }
}

fn spawn_engine(handle: &tauri::AppHandle) -> Option<Child> {
    let engine = bundled_engine_dir(handle)
        .or_else(|| {
            let dev = dev_engine_dir();
            if dev.join("app.py").exists() {
                Some(dev)
            } else {
                None
            }
        })
        .or_else(|| {
            // Last resort: next to the executable (portable-folder layouts).
            let exe_dir = std::env::current_exe().ok()?.parent()?.to_path_buf();
            let dir = exe_dir.join("engine").join("neon");
            dir.join("app.py").exists().then_some(dir)
        })?;

    let python = engine_python(&engine);
    match Command::new(&python)
        .arg("app.py")
        .current_dir(&engine)
        .env("NEONCLIPPING_PORT", "8770")
        .env("NEONCLIPPING_NO_AUTOUPDATE", "1") // Clipper ships its own updates
        .spawn()
    {
        Ok(child) => Some(child),
        Err(e) => {
            eprintln!("Clipper: failed to start engine with {:?}: {e}", python);
            None
        }
    }
}

fn kill_engine(handle: &tauri::AppHandle) {
    if let Some(state) = handle.try_state::<EngineChild>() {
        if let Ok(mut guard) = state.0.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let child = spawn_engine(app.handle());
            app.manage(EngineChild(Mutex::new(child)));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Clipper");

    app.run(|handle, event| {
        if let tauri::RunEvent::ExitRequested { .. } = event {
            kill_engine(handle);
        }
    });
}
