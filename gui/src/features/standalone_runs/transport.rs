//! Reads of the standalone run history; every reply is checked before it is kept.
use crate::{
    client::Api,
    model::Problem,
    standalone_runs::{Detail, List, Loaded, PAGE_SIZE, Query, Reply, valid_name},
    transport::problem,
};

pub async fn read(api: &Api, token: &str, query: &Query) -> Result<Reply, Problem> {
    let days = query.days.to_string();
    let limit = PAGE_SIZE.to_string();
    let offset = query.offset.to_string();
    let mut parameters = vec![
        ("days", days.as_str()),
        ("limit", limit.as_str()),
        ("offset", offset.as_str()),
    ];
    if !query.status.is_empty() {
        parameters.push(("status", query.status));
    }
    let list: List = api
        .get(token, &["v1", "standalone-runs"], &parameters)
        .await
        .map_err(problem)?;
    check_list(&list, query)?;
    let detail = match query.selection.as_deref() {
        Some(name) if valid_name(name) => {
            let result: Result<Detail, _> = api
                .get(token, &["v1", "standalone-runs", name], &[])
                .await
                .map_err(problem);
            Some(match result {
                Err(Problem::Unauthorized) => return Err(Problem::Unauthorized),
                Ok(detail) if detail.run_id != name => Err(Problem::Response),
                result => result.map(Box::new),
            })
        }
        Some(_) => Some(Err(Problem::NotFound)),
        None => None,
    };
    Ok(Reply::Loaded(Box::new(Loaded {
        query: query.clone(),
        list,
        detail,
    })))
}

/// A reply that does not match the request, or carries a name that is not a folder name, is
/// rejected as a whole rather than shown in part.
pub(crate) fn check_list(list: &List, query: &Query) -> Result<(), Problem> {
    let bounded = list.rows.len() <= PAGE_SIZE
        && list.window_days == query.days
        && list.rows.len() as u64 <= list.total
        && list.folders_examined <= 1000
        && list.total <= list.folders_examined
        && list.rows.iter().all(|row| valid_name(&row.report_run_id));
    if bounded {
        Ok(())
    } else {
        Err(Problem::Response)
    }
}

/// One cheap read (today only, one row) that says whether the backend has the route. A 404
/// means it is off; any other failure is an ordinary read problem and is not taken as "off".
pub(crate) async fn probe(api: &Api, token: &str) -> Result<bool, Problem> {
    let result: Result<List, _> = api
        .get(
            token,
            &["v1", "standalone-runs"],
            &[("days", "1"), ("limit", "1")],
        )
        .await
        .map_err(problem);
    match result {
        Ok(_) => Ok(true),
        Err(Problem::NotFound) => Ok(false),
        Err(problem) => Err(problem),
    }
}

/// The route check on its own thread, so the Runs poll sequence is not touched. It sends one
/// request per unlock; the answer is `Some(on)` or `None` when the check itself failed.
pub struct Probe {
    session: u64,
    reply: std::sync::mpsc::Receiver<Option<bool>>,
}

impl Probe {
    pub fn start(
        api: Api,
        token: std::sync::Arc<zeroize::Zeroizing<String>>,
        session: u64,
        repaint: impl Fn() + Send + 'static,
    ) -> Self {
        let (sender, reply) = std::sync::mpsc::channel();
        let failed = sender.clone();
        let spawned = std::thread::Builder::new()
            .name("taskbot-standalone-probe".into())
            .spawn(move || {
                let answer = tokio::runtime::Builder::new_current_thread()
                    .enable_all()
                    .build()
                    .ok()
                    .and_then(|runtime| runtime.block_on(probe(&api, token.as_str())).ok());
                let _ = sender.send(answer);
                repaint();
            });
        if spawned.is_err() {
            let _ = failed.send(None);
        }
        Self { session, reply }
    }

    pub fn session(&self) -> u64 {
        self.session
    }

    /// `None` while the check runs. A thread that panicked or a closed channel is a failed
    /// check (`Some(None)`), so the next unlock asks again instead of waiting for ever.
    pub fn poll(&self) -> Option<Option<bool>> {
        match self.reply.try_recv() {
            Ok(answer) => Some(answer),
            Err(std::sync::mpsc::TryRecvError::Empty) => None,
            Err(std::sync::mpsc::TryRecvError::Disconnected) => Some(None),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::Probe;

    fn probe_with(reply: std::sync::mpsc::Receiver<Option<bool>>) -> Probe {
        Probe { session: 3, reply }
    }

    #[test]
    fn a_probe_thread_that_died_counts_as_a_failed_check() {
        let (sender, receiver) = std::sync::mpsc::channel::<Option<bool>>();
        let probe = probe_with(receiver);
        assert_eq!(probe.poll(), None, "no answer yet while the thread lives");
        let thread = std::thread::spawn(move || {
            let _sender = sender;
            panic!("the check thread panics");
        });
        assert!(thread.join().is_err());
        assert_eq!(probe.poll(), Some(None), "a dead thread is a failed check");
    }

    #[test]
    fn a_dropped_channel_is_a_failed_check_and_an_answer_is_kept() {
        let (sender, receiver) = std::sync::mpsc::channel::<Option<bool>>();
        let probe = probe_with(receiver);
        sender.send(Some(true)).unwrap();
        drop(sender);
        assert_eq!(probe.poll(), Some(Some(true)), "a sent answer wins");
        assert_eq!(probe.poll(), Some(None), "then the closed channel fails");
    }
}
