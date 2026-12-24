use std::{
    net::{Ipv4Addr, Ipv6Addr, SocketAddr},
    time::Duration,
};

const WRITE_TIMEOUT: Duration = Duration::from_secs(60);

use reqwest::{Client, Method, Response, StatusCode, Url, header};
use serde::{Serialize, de::DeserializeOwned};
use uuid::Uuid;

use crate::{
    controller::write_policy::{BatchSubmission, SettingsBaseline},
    wire::*,
};

pub struct Api {
    http: Client,
    origin: Url,
}

pub enum Error {
    Unreachable,
    TimedOut,
    Protocol,
    Http { status: StatusCode, body: ErrorBody },
}

impl Error {
    pub fn unauthorized(&self) -> bool {
        matches!(
            self,
            Self::Http {
                status: StatusCode::UNAUTHORIZED,
                ..
            }
        )
    }
}

#[derive(Clone)]
pub struct Origin(Url);

impl Origin {
    pub fn port(&self) -> u16 {
        self.0
            .port_or_known_default()
            .expect("validated HTTP origin")
    }

    pub fn canonical(&self) -> String {
        self.0.origin().ascii_serialization()
    }

    pub fn parse(origin: &str) -> Result<Self, &'static str> {
        let invalid = "Enter a loopback HTTP or HTTPS origin, such as http://127.0.0.1:8765.";
        let (scheme, authority) = origin.split_once("://").ok_or(invalid)?;
        if !matches!(scheme, "http" | "https") {
            return Err(invalid);
        }
        let allowed = ["127.0.0.1", "[::1]", "localhost"].iter().any(|host| {
            authority == *host
                || authority
                    .strip_prefix(host)
                    .and_then(|suffix| suffix.strip_prefix(':'))
                    .is_some_and(|port| {
                        port.parse::<u16>().is_ok_and(|value| value > 0)
                            && port.bytes().all(|byte| byte.is_ascii_digit())
                    })
        });
        if !allowed {
            return Err(invalid);
        }
        Url::parse(origin).map(Self).map_err(|_| invalid)
    }
}

impl Api {
    #[cfg(test)]
    pub fn new(origin: &str) -> Result<Self, &'static str> {
        Self::from_origin(Origin::parse(origin)?)
    }

    pub fn from_origin(origin: Origin) -> Result<Self, &'static str> {
        Self::with_builder(origin, Client::builder())
    }

    fn with_builder(
        Origin(origin): Origin,
        builder: reqwest::ClientBuilder,
    ) -> Result<Self, &'static str> {
        let port = origin
            .port_or_known_default()
            .expect("validated HTTP origin");
        let http = builder
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .connect_timeout(Duration::from_secs(2))
            .timeout(Duration::from_secs(4))
            .resolve_to_addrs(
                "localhost",
                &[
                    SocketAddr::from((Ipv4Addr::LOCALHOST, port)),
                    SocketAddr::from((Ipv6Addr::LOCALHOST, port)),
                ],
            )
            .build()
            .map_err(|_| "Could not initialize the local HTTP client.")?;
        Ok(Self { http, origin })
    }

    fn url<'a>(&self, segments: impl IntoIterator<Item = &'a str>) -> Url {
        let mut url = self.origin.clone();
        url.path_segments_mut().unwrap().clear().extend(segments);
        url
    }

    async fn checked(request: reqwest::RequestBuilder) -> Result<Response, Error> {
        let response = request.send().await.map_err(network_error)?;
        Self::checked_response(response).await
    }

    async fn checked_response(response: Response) -> Result<Response, Error> {
        if response.status().is_success() {
            return Ok(response);
        }
        let status = response.status();
        let retry_after = read_header(&response, header::RETRY_AFTER)
            .ok()
            .and_then(|seconds| seconds.parse().ok())
            .map(Duration::from_secs);
        // Only interpret schema-defined error metadata. Never format bodies in diagnostics.
        let envelope = response.json::<ErrorEnvelope>().await;
        let mut body = match envelope {
            Ok(envelope) => envelope.error,
            Err(error) if error.is_timeout() || error.is_body() => {
                return Err(network_error(error));
            }
            Err(_) => ErrorBody {
                code: String::new(),
                message: String::new(),
                items: vec![],
                retry_after: None,
            },
        };
        body.retry_after = retry_after;
        Err(Error::Http { status, body })
    }

    pub(crate) async fn get<T: DeserializeOwned>(
        &self,
        token: &str,
        path: &[&str],
        query: &[(&str, &str)],
    ) -> Result<T, Error> {
        let request = self
            .http
            .get(self.url(path.iter().copied()))
            .bearer_auth(token)
            .query(query);
        Self::checked(request)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    pub(crate) async fn search_customers(
        &self,
        token: &str,
        filters: &crate::search::Filters,
        numbers: &crate::search::Numbers,
    ) -> Result<crate::search::WireRecords, Error> {
        #[derive(Serialize)]
        struct Body<'a> {
            #[serde(flatten)]
            filters: &'a crate::search::Filters,
            #[serde(skip_serializing_if = "Vec::is_empty")]
            customer_numbers: Vec<&'a str>,
        }
        let request = self
            .http
            .post(self.url(["v1", "customers", "search"]))
            .bearer_auth(token)
            .json(&Body {
                filters,
                customer_numbers: numbers.values().collect(),
            });
        Self::checked(request)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    pub(crate) async fn dedupe_post<T: DeserializeOwned>(
        &self,
        token: &str,
        path: &[&str],
        body: Option<impl Serialize>,
        key: Option<Uuid>,
    ) -> Result<T, Error> {
        let mut request = self
            .http
            .post(self.url(path.iter().copied()))
            .bearer_auth(token);
        if let Some(body) = body {
            request = request.json(&body);
        }
        if let Some(key) = key {
            request = request.header("Idempotency-Key", key.to_string());
        }
        Self::checked(request)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    /// A decision on something the owner reviewed: `fingerprint` names what was on the screen.
    pub(crate) async fn reviewed_post<T: DeserializeOwned>(
        &self,
        token: &str,
        path: &[&str],
        body: impl Serialize,
        key: Option<Uuid>,
        fingerprint: &str,
    ) -> Result<T, Error> {
        let mut request = self
            .http
            .post(self.url(path.iter().copied()))
            .bearer_auth(token)
            .json(&body)
            .header(header::IF_MATCH, format!("\"{fingerprint}\""));
        if let Some(key) = key {
            request = request.header("Idempotency-Key", key.to_string());
        }
        Self::checked(request)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    /// A request with its own timeout, for the DB2 preview reads that can take seconds (P9).
    pub(crate) async fn timed<B: Serialize + ?Sized>(
        &self,
        method: Method,
        token: &str,
        path: &[&str],
        query: &[(&str, &str)],
        body: Option<&B>,
        timeout: Duration,
    ) -> Result<Response, Error> {
        let mut request = self
            .http
            .request(method, self.url(path.iter().copied()))
            .timeout(timeout)
            .bearer_auth(token)
            .query(query);
        if let Some(body) = body {
            request = request.json(body);
        }
        Self::checked(request).await
    }

    pub(crate) async fn timed_json<T: DeserializeOwned, B: Serialize + ?Sized>(
        &self,
        method: Method,
        token: &str,
        path: &[&str],
        query: &[(&str, &str)],
        body: Option<&B>,
        timeout: Duration,
    ) -> Result<T, Error> {
        self.timed(method, token, path, query, body, timeout)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    pub(crate) async fn conditional_get<T: DeserializeOwned>(
        &self,
        token: &str,
        path: &[&str],
        query: &[(&str, &str)],
        etag: Option<&str>,
    ) -> Result<Option<(T, String)>, Error> {
        let mut request = self
            .http
            .get(self.url(path.iter().copied()))
            .bearer_auth(token)
            .query(query);
        if let Some(etag) = etag {
            request = request.header(header::IF_NONE_MATCH, etag);
        }
        let response = request.send().await.map_err(network_error)?;
        if response.status() == reqwest::StatusCode::NOT_MODIFIED {
            return if etag.is_some() {
                Ok(None)
            } else {
                Err(Error::Protocol)
            };
        }
        let response = Self::checked_response(response).await?;
        let etag = response
            .headers()
            .get(header::ETAG)
            .and_then(|value| value.to_str().ok())
            .filter(|value| value.starts_with('"') && value.ends_with('"'))
            .ok_or(Error::Protocol)?
            .to_owned();
        Ok(Some((response.json().await.map_err(network_error)?, etag)))
    }

    /// Only an authenticated, schema-valid response may identify a local launcher.
    pub(crate) async fn launcher(&self, token: &str) -> Option<uuid::Uuid> {
        let reply = self
            .http
            .get(self.url(["v1", "runs"]))
            .bearer_auth(token)
            .header("X-TaskBot-Launcher", "identify")
            .query(&[("limit", "1")])
            .send()
            .await
            .ok()?;
        if !reply.status().is_success() {
            return None;
        }
        let id = reply
            .headers()
            .get("X-TaskBot-Launcher")?
            .to_str()
            .ok()?
            .parse::<uuid::Uuid>()
            .ok()?;
        reply.json::<Vec<Run>>().await.ok()?;
        (id.get_version_num() == 4).then_some(id)
    }

    pub async fn answers_health(&self) -> bool {
        self.http
            .get(self.url(["v1", "health"]))
            .send()
            .await
            .is_ok()
    }

    pub async fn health(&self, token: &str) -> Result<Health, Error> {
        self.get(token, &["v1", "health"], &[]).await
    }

    pub async fn operators(&self, token: &str) -> Result<Vec<Operator>, Error> {
        self.get(token, &["v1", "operators"], &[]).await
    }

    pub async fn runs(
        &self,
        token: &str,
        operator_id: Option<&str>,
        limit: usize,
    ) -> Result<Vec<Run>, Error> {
        let limit = limit.to_string();
        let mut query = vec![("limit", limit.as_str())];
        if let Some(operator_id) = operator_id {
            query.push(("operator_id", operator_id));
        }
        self.get(token, &["v1", "runs"], &query).await
    }

    pub async fn open_batches(&self, token: &str, limit: usize) -> Result<Vec<Batch>, Error> {
        self.get(
            token,
            &["v1", "batches"],
            &[("status", "open"), ("limit", &limit.to_string())],
        )
        .await
    }

    pub async fn totals(&self, token: &str, id: Uuid) -> Result<RunTotals, Error> {
        self.get(token, &["v1", "runs", &id.to_string(), "totals"], &[])
            .await
    }
}

fn network_error(error: reqwest::Error) -> Error {
    if error.is_timeout() {
        Error::TimedOut
    } else if error.is_decode() || error.is_builder() {
        Error::Protocol
    } else {
        Error::Unreachable
    }
}

// Phase 2 and 3 endpoints do not have any UI dispatch in Phase 1.
#[allow(
    dead_code,
    reason = "Checked against the fixtures before wiring the later screens"
)]
impl Api {
    async fn write<T: Serialize + ?Sized>(
        &self,
        method: Method,
        token: &str,
        path: &[&str],
        body: Option<&T>,
        condition: Option<(header::HeaderName, &str)>,
    ) -> Result<Response, Error> {
        let mut request = self.write_request(method, token, path);
        if let Some(body) = body {
            request = request.json(body);
        }
        if let Some((name, value)) = condition {
            request = request.header(name, value);
        }
        Self::checked(request).await
    }

    fn write_request(&self, method: Method, token: &str, path: &[&str]) -> reqwest::RequestBuilder {
        self.http
            .request(method, self.url(path.iter().copied()))
            .timeout(WRITE_TIMEOUT)
            .bearer_auth(token)
    }

    pub async fn settings(&self, token: &str) -> Result<(Settings, String), Error> {
        let request = self
            .http
            .get(self.url(["v1", "settings"]))
            .bearer_auth(token);
        with_etag(Self::checked(request).await?).await
    }

    pub async fn patch_settings(
        &self,
        token: &str,
        baseline: &SettingsBaseline,
        patch: &SettingsPatch,
    ) -> Result<(Settings, String), Error> {
        let response = self
            .write(
                Method::PATCH,
                token,
                &["v1", "settings"],
                Some(patch),
                Some((header::IF_MATCH, baseline.if_match())),
            )
            .await?;
        with_etag(response).await
    }

    pub async fn settings_history(&self, token: &str) -> Result<Vec<SettingsChange>, Error> {
        self.get(token, &["v1", "settings", "history"], &[]).await
    }

    pub async fn operator(&self, token: &str, id: &str) -> Result<Operator, Error> {
        self.get(token, &["v1", "operators", id], &[]).await
    }

    pub async fn create_operator(
        &self,
        token: &str,
        body: &OperatorCreate,
    ) -> Result<Operator, Error> {
        self.write(Method::POST, token, &["v1", "operators"], Some(body), None)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    pub async fn patch_operator(
        &self,
        token: &str,
        id: &str,
        body: &OperatorPatch,
    ) -> Result<Operator, Error> {
        self.write(
            Method::PATCH,
            token,
            &["v1", "operators", id],
            Some(body),
            None,
        )
        .await?
        .json()
        .await
        .map_err(network_error)
    }

    pub async fn delete_operator(&self, token: &str, id: &str) -> Result<OperatorDeleted, Error> {
        self.write::<()>(Method::DELETE, token, &["v1", "operators", id], None, None)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    pub async fn put_credentials(
        &self,
        token: &str,
        id: &str,
        body: &Credentials,
    ) -> Result<(), Error> {
        no_content(
            self.write(
                Method::PUT,
                token,
                &["v1", "operators", id, "credentials"],
                Some(body),
                None,
            )
            .await?,
        )
    }

    pub async fn create_batch(
        &self,
        token: &str,
        submission: &BatchSubmission,
    ) -> Result<(Batch, String, bool), Error> {
        let id = submission.operator();
        let key = submission.idempotency_key();
        let body = BatchCreate {
            customer_numbers: submission.text(),
        };
        let response = self
            .write(
                Method::POST,
                token,
                &["v1", "operators", id, "batches"],
                Some(&body),
                Some((header::HeaderName::from_static("idempotency-key"), key)),
            )
            .await?;
        let created = match response.status() {
            StatusCode::CREATED => true,
            StatusCode::OK => false,
            _ => return Err(Error::Protocol),
        };
        let location = read_header(&response, header::LOCATION)?;
        let batch: Batch = response.json().await.map_err(network_error)?;
        if location != format!("/v1/batches/{}", batch.batch_id) {
            return Err(Error::Protocol);
        }
        Ok((batch, location, created))
    }

    /// Ask for database maintenance with a key, or cancel a request without one. The API
    /// can read a whole report before it answers, so this has the long write timeout.
    pub(crate) async fn maintenance_post(
        &self,
        token: &str,
        path: &[&str],
        key: Option<Uuid>,
    ) -> Result<crate::maintenance::Job, Error> {
        let key = key.map(|key| key.to_string());
        let body = key
            .as_ref()
            .map(|_| serde_json::json!({"owner_confirmed": true}));
        let header = key
            .as_deref()
            .map(|key| (header::HeaderName::from_static("idempotency-key"), key));
        self.write(Method::POST, token, path, body.as_ref(), header)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    pub(crate) async fn maintenance_job(
        &self,
        token: &str,
        id: Uuid,
    ) -> Result<crate::maintenance::Job, Error> {
        let id = id.to_string();
        self.get(token, &["v1", "maintenance", "jobs", &id], &[])
            .await
    }

    pub(crate) async fn owner_challenge(
        &self,
        token: &str,
        work: crate::owner_action::Work,
        operator: &str,
        day: Option<chrono::NaiveDate>,
    ) -> Result<crate::owner_action::Challenge, Error> {
        let body = serde_json::json!({"action": work, "operator_id": operator, "day": day});
        let path = &["v1", "owner-actions", "challenges"];
        self.write(Method::POST, token, path, Some(&body), None)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    /// Close a challenge: which job did the request with this key start, if any?
    pub(crate) async fn owner_close(
        &self,
        token: &str,
        work: crate::owner_action::Work,
        challenge: Uuid,
        key: Uuid,
    ) -> Result<Option<Uuid>, Error> {
        let (body, key) = (serde_json::json!({"action": work}), key.to_string());
        let id = challenge.to_string();
        let path = &["v1", "owner-actions", "challenges", &id, "close"];
        let named = (header::HeaderName::from_static("idempotency-key"), &*key);
        self.write(Method::POST, token, path, Some(&body), Some(named))
            .await?
            .json::<crate::owner_action::Closed>()
            .await
            .map(|closed| closed.job_id)
            .map_err(network_error)
    }

    /// Send an action that the owner confirmed. The API keeps the client's name in its audit.
    pub(crate) async fn confirmed_post<T: DeserializeOwned>(
        &self,
        token: &str,
        path: &[&str],
        key: Uuid,
        body: &impl Serialize,
    ) -> Result<T, Error> {
        let request = self
            .write_request(Method::POST, token, path)
            .header("idempotency-key", key.to_string())
            .header("x-taskbot-client", "gui")
            .json(body);
        Self::checked(request)
            .await?
            .json()
            .await
            .map_err(network_error)
    }

    pub async fn batch(&self, token: &str, id: Uuid) -> Result<Batch, Error> {
        self.get(token, &["v1", "batches", &id.to_string()], &[])
            .await
    }

    pub async fn batch_items(
        &self,
        token: &str,
        id: Uuid,
        offset: usize,
    ) -> Result<Vec<BatchItem>, Error> {
        self.get(
            token,
            &["v1", "batches", &id.to_string(), "items"],
            &[("offset", &offset.to_string())],
        )
        .await
    }

    pub async fn delete_batch(&self, token: &str, id: Uuid) -> Result<(), Error> {
        self.delete(token, &["v1", "batches", &id.to_string()])
            .await
    }

    pub(crate) async fn delete(&self, token: &str, path: &[&str]) -> Result<(), Error> {
        let answer = self.write::<()>(Method::DELETE, token, path, None, None);
        no_content(answer.await?)
    }

    pub async fn queue_runs(
        &self,
        token: &str,
        submission: &crate::run_queue::Submission,
    ) -> Result<crate::run_queue::ResultRows, Error> {
        let input = &submission.review.request;
        let path = match &input.operator {
            Some(id) => vec!["v1", "operators", id.as_str(), "runs"],
            None => vec!["v1", "runs"],
        };
        let response = Self::checked(
            self.write_request(Method::POST, token, &path)
                .header("Idempotency-Key", submission.key.to_string())
                .header(header::CONTENT_TYPE, "application/json")
                .body(input.body.to_vec()),
        )
        .await?;
        let replayed = match response.status() {
            StatusCode::OK => true,
            StatusCode::ACCEPTED => false,
            _ => return Err(Error::Protocol),
        };
        use crate::run_queue::ResultRows;
        if input.operator.is_some() {
            let run = response.json().await.map_err(network_error)?;
            Ok(ResultRows::single(run, input.mode, replayed))
        } else {
            let data = response.json().await.map_err(network_error)?;
            Ok(ResultRows::all(data, input.mode, replayed))
        }
    }

    pub async fn cancel_run(&self, token: &str, id: Uuid) -> Result<Run, Error> {
        self.write::<()>(
            Method::POST,
            token,
            &["v1", "runs", &id.to_string(), "cancel"],
            None,
            None,
        )
        .await?
        .json()
        .await
        .map_err(network_error)
    }

    pub async fn run(&self, token: &str, id: Uuid) -> Result<Run, Error> {
        self.get(token, &["v1", "runs", &id.to_string()], &[]).await
    }

    pub async fn run_items(&self, token: &str, id: Uuid) -> Result<Vec<RunItem>, Error> {
        self.get(token, &["v1", "runs", &id.to_string(), "items"], &[])
            .await
    }
}

fn no_content(response: Response) -> Result<(), Error> {
    if response.status() == StatusCode::NO_CONTENT {
        Ok(())
    } else {
        Err(Error::Protocol)
    }
}

fn read_header(response: &Response, name: header::HeaderName) -> Result<String, Error> {
    response
        .headers()
        .get(name)
        .and_then(|value| value.to_str().ok())
        .map(str::to_owned)
        .ok_or(Error::Protocol)
}

async fn with_etag(response: Response) -> Result<(Settings, String), Error> {
    let etag = read_header(&response, header::ETAG)?;
    let settings: Settings = response.json().await.map_err(network_error)?;
    if etag != format!("\"{}\"", settings.version) {
        return Err(Error::Protocol);
    }
    Ok((settings, etag))
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_write_request_gets_sixty_seconds() {
        let api = Api::new("http://127.0.0.1:1").unwrap();
        let request = api
            .write_request(
                reqwest::Method::POST,
                crate::synthetic::TOKEN,
                &["v1", "operators", "operator_01", "batches"],
            )
            .build()
            .unwrap();
        assert_eq!(request.timeout(), Some(&Duration::from_secs(60)));
    }
    use super::*;

    #[tokio::test]
    async fn explicit_proxy_is_cleared_and_localhost_is_pinned() {
        struct RejectDns;
        impl reqwest::dns::Resolve for RejectDns {
            fn resolve(&self, _: reqwest::dns::Name) -> reqwest::dns::Resolving {
                Box::pin(async {
                    Err(std::io::Error::other("fixture resolver refuses all DNS").into())
                })
            }
        }
        let poison = crate::fixture::bind(0).await.unwrap();
        let proxy =
            reqwest::Proxy::all(format!("http://{}", poison.local_addr().unwrap())).unwrap();
        let origin =
            crate::fixture::serve_test(crate::fixture::Scenario::Populated, chrono::Utc::now())
                .await;
        let api = Api::with_builder(
            Origin::parse(&origin).unwrap(),
            Client::builder()
                .proxy(proxy)
                .dns_resolver(std::sync::Arc::new(RejectDns)),
        )
        .unwrap();
        assert!(api.health(crate::fixture::TOKEN).await.is_ok());
    }

    #[tokio::test]
    async fn slow_response_has_a_distinct_error() {
        let address =
            crate::fixture::serve_test(crate::fixture::Scenario::ApiSlow, chrono::Utc::now()).await;
        let api = Api::new(&address).unwrap();
        let request = api
            .http
            .get(api.url(["v1", "health"]))
            .timeout(Duration::from_millis(35));
        assert!(matches!(Api::checked(request).await, Err(Error::TimedOut)));
    }
    #[test]
    fn rejects_nonliteral_authority_and_nonorigin_urls() {
        for origin in [
            "http://localhost.evil.invalid",
            "http://127.1",
            "http://2130706433",
            "http://127.0.0.2",
            "http://localhost/",
            "http://localhost/a",
            "http://localhost?",
            "http://localhost#",
            "http://x@localhost",
            "http://localhost\\evil",
            "http://localhost:0",
            "http://localhost:",
            "ftp://localhost",
            "http://localhost:\n80",
            "http://%6cocalhost",
        ] {
            assert!(Api::new(origin).is_err(), "{origin}");
        }
        for origin in [
            "http://127.0.0.1:8765",
            "https://localhost",
            "http://[::1]:9100",
        ] {
            assert!(Api::new(origin).is_ok(), "{origin}");
        }
    }

    #[tokio::test]
    async fn refuses_a_redirect_even_to_another_loopback_port() {
        let redirected = crate::fixture::bind(0).await.unwrap();
        let destination = format!("http://{}/v1/health", redirected.local_addr().unwrap());
        let fixture = crate::fixture::bind(0).await.unwrap();
        let origin = format!("http://{}", fixture.local_addr().unwrap());
        let app = axum::Router::new().route(
            "/v1/health",
            axum::routing::get(
                move || async move { axum::response::Redirect::temporary(&destination) },
            ),
        );
        let fixture_task = tokio::spawn(async { axum::serve(fixture, app).await.unwrap() });
        let api = Api::new(&origin).unwrap();
        assert!(matches!(
            api.health(crate::fixture::TOKEN).await,
            Err(Error::Http {
                status: StatusCode::TEMPORARY_REDIRECT,
                ..
            })
        ));
        assert!(
            tokio::time::timeout(Duration::from_millis(75), redirected.accept())
                .await
                .is_err()
        );
        fixture_task.abort();
    }
}
