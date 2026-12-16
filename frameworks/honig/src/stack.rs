//! The server of the production stack: the `gateway` module, generated from `openapi-gateway.json`, with cache-aside
//! reads in process through moka over Postgres.

use std::time::Duration;

use honig::ApiError;
use moka::sync::Cache;

use crate::gateway::{self, operations as ops, types};
use crate::store;

pub struct Stack {
    dataset: Vec<types::Item>,
    /// `item:{id}`, 1 second.
    items: Cache<i32, types::Item>,
    /// `user:{id}`, 30 seconds.
    users: Cache<i32, types::User>,
}

impl Stack {
    pub fn new(dataset: Vec<types::Item>) -> Self {
        Self {
            dataset,
            items: Cache::builder().time_to_live(Duration::from_secs(1)).build(),
            users: Cache::builder().time_to_live(Duration::from_secs(30)).build(),
        }
    }
}

impl gateway::Api for Stack {
    /// The edge verified the token through authsvc before it forwarded the request.
    type BearerAuth = ();

    async fn verify_bearer_auth(&self, _: &str, _: &honig::Request) -> Result<Option<()>, ApiError> {
        Ok(Some(()))
    }

    async fn public_baseline_get(
        &self,
        req: ops::public_baseline_get::HandlerRequest,
    ) -> Result<ops::public_baseline_get::Response, ApiError> {
        Ok(ops::public_baseline_get::Response::Ok((req.params.a + req.params.b).to_string()))
    }

    async fn public_json_get(
        &self,
        req: ops::public_json_get::HandlerRequest,
    ) -> Result<ops::public_json_get::Response, ApiError> {
        let count = req.params.count.get();
        let m = i64::from(req.params.m);
        let items = self
            .dataset
            .iter()
            .take(count.unsigned_abs() as usize)
            .map(|item| {
                types::ProcessedItem::builder()
                    .id(item.id)
                    .name(item.name.clone())
                    .category(item.category.clone())
                    .price(item.price)
                    .quantity(item.quantity)
                    .active(item.active)
                    .tags(item.tags.clone())
                    .rating(item.rating.clone())
                    .total(i64::from(item.price) * i64::from(item.quantity) * m)
                    .build()
            })
            .collect();
        Ok(ops::public_json_get::Response::Ok(types::JsonResponse::new(items, count)))
    }

    async fn api_items_get(
        &self,
        req: ops::api_items_get::HandlerRequest<Self>,
    ) -> Result<ops::api_items_get::Response, ApiError> {
        let id = req.params.id;
        if let Some(item) = self.items.get(&id) {
            return Ok(ops::api_items_get::Response::ok(item, Some(types::ApiItemsGetOkXCache::Hit)));
        }
        let Some(item) = store::item(id).await? else { return Ok(ops::api_items_get::Response::NotFound) };
        self.items.insert(id, item.clone());
        Ok(ops::api_items_get::Response::ok(item, Some(types::ApiItemsGetOkXCache::Miss)))
    }

    async fn api_items_post(
        &self,
        req: ops::api_items_post::HandlerRequest<Self>,
    ) -> Result<ops::api_items_post::Response, ApiError> {
        let id = req.params.id;
        let body = &req.params.body;
        let updated = store::update_item(id, &body.name, body.price, body.quantity).await?;
        self.items.invalidate(&id);
        Ok(if updated { ops::api_items_post::Response::NoContent } else { ops::api_items_post::Response::NotFound })
    }

    async fn api_me_get(
        &self,
        req: ops::api_me_get::HandlerRequest<Self>,
    ) -> Result<ops::api_me_get::Response, ApiError> {
        let id = req.params.x_user_id;
        if let Some(user) = self.users.get(&id) {
            return Ok(ops::api_me_get::Response::ok(user, Some(types::GetOkXCache::Hit)));
        }
        let Some(user) = store::user(id).await? else {
            return Err(std::io::Error::other("no user has the id of X-User-Id").into());
        };
        self.users.insert(id, user.clone());
        Ok(ops::api_me_get::Response::ok(user, Some(types::GetOkXCache::Miss)))
    }
}
