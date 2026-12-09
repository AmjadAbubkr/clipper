//! Clipper desktop shell.
//!
//! On startup it launches the Python clipping engine (`engine/neon/app.py`)
//! as a sidecar on http://127.0.0.1:8770 and shows a loading page
//! (`apps/desktop/src/index.html`) that polls the engine's /healthz endpoint
//! and then hands the window over to the real one-card UI at /simple.
//!
//! TODO(M2): keep the Child handle in managed state and kill it on
//! RunEvent::ExitRequested so closing Clipper also stops the engine
//! (today the child is forgotten and may outlive the window, holding the
//! port). Also resolve the engine directory from the bundled resources in
//! release builds instead of the repo checkout layout used in dev.

use std::path::PathBuf;
use std::process::Command;

/// Directory containing app.py. In dev this is `<repo>/engine/neon`
/// (relative to this crate's manifest dir); release builds switch to the
/// bundled resources path (see tauri.conf.json `bundle.resources`).
fn engine_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..").join("engine").join("neon")
}

/// The engine's private venv interpreter when present, else `python` on PATH.
fn engine_python(engine: &PathBuf) -> PathBuf {
    let venv = engine.join(".venv").join("Scripts").join("python.exe");
    if venv.exists() {
        venv
    } else {
        PathBuf::from("python")
    }
}

fn spawn_engine() {
    let engine = engine_dir();
    if !engine.join("app.py").exists() {
        eprintln!(
            "Clipper: engine not found at {} — start it manually with engine/neon/run.ps1",
            engine.display()
        );
        return;
    }
    let python = engine_python(&engine);
    match Command::new(&python)
        .arg("app.py")
        .current_dir(&engine)
        .env("NEONCLIPPING_PORT", "8770")
        .env("NEONCLIPPING_NO_AUTOUPDATE", "1") // Clipper ships its own updates
        .spawn()
    {
        Ok(child) => {
            // Intentionally forgotten for the scaffold; see TODO(M2) above.
            std::mem::forget(child);
        }
        Err(e) => eprintln!("Clipper: failed to start engine with {:?}: {e}", python),
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|_app| {
            spawn_engine();
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running Clipper");
}
