//! A tiny HTTP server that imitates GitHub's release downloads, for the update-channel tests.
//!
//! It is deliberately dumb and can be told to misbehave (error status, redirect, wrong
//! bytes), so every attack the plan cares about is exercised through the real client code.

#![allow(dead_code)]

use std::collections::BTreeMap;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::thread;

use explorer_core::fsutil::sha256_bytes;
use explorer_core::release::{LatestRelease, PlatformRelease, PLATFORM_WINDOWS};
use explorer_core::testkit::TestKeys;

#[derive(Clone)]
pub enum Reply {
    Ok(Vec<u8>),
    Status(u16),
    Redirect(String),
}

pub struct Server {
    /// `http://127.0.0.1:<port>/o/r/releases`
    pub base: String,
    routes: Arc<Mutex<BTreeMap<String, Reply>>>,
}

pub const SETUP: &str = "EU-Data-Explorer_0.0.2_x64-setup.exe";
pub const LATEST: &str = "/o/r/releases/latest/download/latest.json";
pub const LATEST_SIG: &str = "/o/r/releases/latest/download/latest.json.minisig";

impl Server {
    pub fn start() -> Server {
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind");
        let port = listener.local_addr().expect("addr").port();
        let routes: Arc<Mutex<BTreeMap<String, Reply>>> = Arc::default();
        let shared = routes.clone();
        thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let routes = shared.clone();
                thread::spawn(move || serve(stream, routes));
            }
        });
        Server {
            base: format!("http://127.0.0.1:{port}/o/r/releases"),
            routes,
        }
    }

    pub fn set(&self, path: &str, reply: Reply) {
        self.routes
            .lock()
            .expect("routes")
            .insert(path.to_string(), reply);
    }

    /// Publish a signed release list plus its installer, like the operator's release step.
    pub fn publish(&self, keys: &TestKeys, version: &str, installer: &[u8]) {
        let mut platforms = BTreeMap::new();
        platforms.insert(
            PLATFORM_WINDOWS.to_string(),
            PlatformRelease {
                file: SETUP.to_string(),
                sha256: sha256_bytes(installer),
                size: installer.len() as u64,
            },
        );
        let latest = LatestRelease {
            format_version: 1,
            version: version.to_string(),
            notes: "notes".into(),
            pub_date: "2026-12-10T10:00:00Z".into(),
            platforms,
        };
        let json = serde_json::to_vec(&latest).expect("json");
        self.set(LATEST, Reply::Ok(json.clone()));
        self.set(LATEST_SIG, Reply::Ok(keys.sign(&json).into_bytes()));
        self.set(
            &format!("/o/r/releases/download/v{version}/{SETUP}"),
            Reply::Ok(installer.to_vec()),
        );
    }
}

fn serve(mut stream: TcpStream, routes: Arc<Mutex<BTreeMap<String, Reply>>>) {
    let mut buffer = [0u8; 4096];
    let Ok(read) = stream.read(&mut buffer) else {
        return;
    };
    let request = String::from_utf8_lossy(&buffer[..read]);
    let path = request
        .lines()
        .next()
        .and_then(|l| l.split(' ').nth(1))
        .unwrap_or("/")
        .to_string();
    let reply = routes.lock().expect("routes").get(&path).cloned();
    let (head, body) = match reply {
        Some(Reply::Ok(body)) => (
            format!(
                "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                body.len()
            ),
            body,
        ),
        Some(Reply::Status(code)) => (
            format!("HTTP/1.1 {code} X\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"),
            Vec::new(),
        ),
        Some(Reply::Redirect(to)) => (
            format!(
                "HTTP/1.1 302 Found\r\nLocation: {to}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            ),
            Vec::new(),
        ),
        None => (
            "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".to_string(),
            Vec::new(),
        ),
    };
    let _ = stream.write_all(head.as_bytes());
    let _ = stream.write_all(&body);
}
