//! One API request on its own thread, outside the app's read poll. `session` lets the app
//! drop an answer that belongs to an earlier unlock.

use std::sync::mpsc;

pub struct Task<Done> {
    session: u64,
    reply: mpsc::Receiver<Done>,
}

impl<Done: Send + 'static> Task<Done> {
    pub fn spawn(
        name: &str,
        session: u64,
        repaint: impl Fn() + Send + 'static,
        work: impl Future<Output = Done> + Send + 'static,
    ) -> Self {
        let (sender, reply) = mpsc::channel();
        // If the thread or its runtime cannot start, the sender drops and `poll` says so.
        let _ = std::thread::Builder::new()
            .name(name.into())
            .spawn(move || {
                if let Ok(runtime) = tokio::runtime::Builder::new_current_thread()
                    .enable_all()
                    .build()
                {
                    let _ = sender.send(runtime.block_on(work));
                }
                drop(sender);
                repaint();
            });
        Self { session, reply }
    }
}

impl<Done> Task<Done> {
    pub fn session(&self) -> u64 {
        self.session
    }

    /// `None` while it runs; `Some(None)` when it ended without an answer.
    pub fn poll(&self) -> Option<Option<Done>> {
        match self.reply.try_recv() {
            Ok(done) => Some(Some(done)),
            Err(mpsc::TryRecvError::Empty) => None,
            Err(mpsc::TryRecvError::Disconnected) => Some(None),
        }
    }
}
