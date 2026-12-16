// This file was generated with `cornucopia`. Do not modify.

#[derive(Debug)]
pub struct UpdateItemParams<T1: crate::StringSql> {
    pub name: T1,
    pub price: i32,
    pub quantity: i32,
    pub id: i32,
}
#[derive(Debug, Clone, PartialEq)]
pub struct ItemById {
    pub id: i32,
    pub name: String,
    pub category: String,
    pub price: i32,
    pub quantity: i32,
    pub active: bool,
    pub tags: postgres_types::Json<Vec<String>>,
    pub rating_score: i32,
    pub rating_count: i32,
}
pub struct ItemByIdBorrowed<'a> {
    pub id: i32,
    pub name: &'a str,
    pub category: &'a str,
    pub price: i32,
    pub quantity: i32,
    pub active: bool,
    pub tags: postgres_types::Json<&'a serde_json::value::RawValue>,
    pub rating_score: i32,
    pub rating_count: i32,
}
impl<'a> From<ItemByIdBorrowed<'a>> for ItemById {
    fn from(
        ItemByIdBorrowed {
            id,
            name,
            category,
            price,
            quantity,
            active,
            tags,
            rating_score,
            rating_count,
        }: ItemByIdBorrowed<'a>,
    ) -> Self {
        Self {
            id,
            name: name.into(),
            category: category.into(),
            price,
            quantity,
            active,
            tags: serde_json::from_str(tags.0.get()).unwrap(),
            rating_score,
            rating_count,
        }
    }
}
#[derive(Debug, Clone, PartialEq)]
pub struct UserById {
    pub id: i32,
    pub name: String,
    pub email: String,
    pub plan: String,
}
pub struct UserByIdBorrowed<'a> {
    pub id: i32,
    pub name: &'a str,
    pub email: &'a str,
    pub plan: &'a str,
}
impl<'a> From<UserByIdBorrowed<'a>> for UserById {
    fn from(
        UserByIdBorrowed {
            id,
            name,
            email,
            plan,
        }: UserByIdBorrowed<'a>,
    ) -> Self {
        Self {
            id,
            name: name.into(),
            email: email.into(),
            plan: plan.into(),
        }
    }
}
use crate::client::async_::GenericClient;
use futures::{self, StreamExt, TryStreamExt};
pub struct ItemByIdQuery<'c, 'a, 's, C: GenericClient, T, const N: usize> {
    client: &'c C,
    params: [&'a (dyn postgres_types::ToSql + Sync); N],
    query: &'static str,
    cached: Option<&'s tokio_postgres::Statement>,
    extractor: fn(&tokio_postgres::Row) -> Result<ItemByIdBorrowed, tokio_postgres::Error>,
    mapper: fn(ItemByIdBorrowed) -> T,
}
impl<'c, 'a, 's, C, T: 'c, const N: usize> ItemByIdQuery<'c, 'a, 's, C, T, N>
where
    C: GenericClient,
{
    pub fn map<R>(self, mapper: fn(ItemByIdBorrowed) -> R) -> ItemByIdQuery<'c, 'a, 's, C, R, N> {
        ItemByIdQuery {
            client: self.client,
            params: self.params,
            query: self.query,
            cached: self.cached,
            extractor: self.extractor,
            mapper,
        }
    }
    pub async fn one(self) -> Result<T, tokio_postgres::Error> {
        let row =
            crate::client::async_::one(self.client, self.query, &self.params, self.cached).await?;
        Ok((self.mapper)((self.extractor)(&row)?))
    }
    pub async fn all(self) -> Result<Vec<T>, tokio_postgres::Error> {
        self.iter().await?.try_collect().await
    }
    pub async fn opt(self) -> Result<Option<T>, tokio_postgres::Error> {
        let opt_row =
            crate::client::async_::opt(self.client, self.query, &self.params, self.cached).await?;
        Ok(opt_row
            .map(|row| {
                let extracted = (self.extractor)(&row)?;
                Ok((self.mapper)(extracted))
            })
            .transpose()?)
    }
    pub async fn iter(
        self,
    ) -> Result<
        impl futures::Stream<Item = Result<T, tokio_postgres::Error>> + 'c,
        tokio_postgres::Error,
    > {
        let stream = crate::client::async_::raw(
            self.client,
            self.query,
            crate::slice_iter(&self.params),
            self.cached,
        )
        .await?;
        let mapped = stream
            .map(move |res| {
                res.and_then(|row| {
                    let extracted = (self.extractor)(&row)?;
                    Ok((self.mapper)(extracted))
                })
            })
            .into_stream();
        Ok(mapped)
    }
}
pub struct UserByIdQuery<'c, 'a, 's, C: GenericClient, T, const N: usize> {
    client: &'c C,
    params: [&'a (dyn postgres_types::ToSql + Sync); N],
    query: &'static str,
    cached: Option<&'s tokio_postgres::Statement>,
    extractor: fn(&tokio_postgres::Row) -> Result<UserByIdBorrowed, tokio_postgres::Error>,
    mapper: fn(UserByIdBorrowed) -> T,
}
impl<'c, 'a, 's, C, T: 'c, const N: usize> UserByIdQuery<'c, 'a, 's, C, T, N>
where
    C: GenericClient,
{
    pub fn map<R>(self, mapper: fn(UserByIdBorrowed) -> R) -> UserByIdQuery<'c, 'a, 's, C, R, N> {
        UserByIdQuery {
            client: self.client,
            params: self.params,
            query: self.query,
            cached: self.cached,
            extractor: self.extractor,
            mapper,
        }
    }
    pub async fn one(self) -> Result<T, tokio_postgres::Error> {
        let row =
            crate::client::async_::one(self.client, self.query, &self.params, self.cached).await?;
        Ok((self.mapper)((self.extractor)(&row)?))
    }
    pub async fn all(self) -> Result<Vec<T>, tokio_postgres::Error> {
        self.iter().await?.try_collect().await
    }
    pub async fn opt(self) -> Result<Option<T>, tokio_postgres::Error> {
        let opt_row =
            crate::client::async_::opt(self.client, self.query, &self.params, self.cached).await?;
        Ok(opt_row
            .map(|row| {
                let extracted = (self.extractor)(&row)?;
                Ok((self.mapper)(extracted))
            })
            .transpose()?)
    }
    pub async fn iter(
        self,
    ) -> Result<
        impl futures::Stream<Item = Result<T, tokio_postgres::Error>> + 'c,
        tokio_postgres::Error,
    > {
        let stream = crate::client::async_::raw(
            self.client,
            self.query,
            crate::slice_iter(&self.params),
            self.cached,
        )
        .await?;
        let mapped = stream
            .map(move |res| {
                res.and_then(|row| {
                    let extracted = (self.extractor)(&row)?;
                    Ok((self.mapper)(extracted))
                })
            })
            .into_stream();
        Ok(mapped)
    }
}
pub struct ItemByIdStmt(&'static str, Option<tokio_postgres::Statement>);
pub fn item_by_id() -> ItemByIdStmt {
    ItemByIdStmt(
        "SELECT id, name, category, price, quantity, active, tags, rating_score, rating_count FROM items WHERE id = $1",
        None,
    )
}
impl ItemByIdStmt {
    pub async fn prepare<'a, C: GenericClient>(
        mut self,
        client: &'a C,
    ) -> Result<Self, tokio_postgres::Error> {
        self.1 = Some(client.prepare(self.0).await?);
        Ok(self)
    }
    pub fn bind<'c, 'a, 's, C: GenericClient>(
        &'s self,
        client: &'c C,
        id: &'a i32,
    ) -> ItemByIdQuery<'c, 'a, 's, C, ItemById, 1> {
        ItemByIdQuery {
            client,
            params: [id],
            query: self.0,
            cached: self.1.as_ref(),
            extractor:
                |row: &tokio_postgres::Row| -> Result<ItemByIdBorrowed, tokio_postgres::Error> {
                    Ok(ItemByIdBorrowed {
                        id: row.try_get(0)?,
                        name: row.try_get(1)?,
                        category: row.try_get(2)?,
                        price: row.try_get(3)?,
                        quantity: row.try_get(4)?,
                        active: row.try_get(5)?,
                        tags: row.try_get(6)?,
                        rating_score: row.try_get(7)?,
                        rating_count: row.try_get(8)?,
                    })
                },
            mapper: |it| ItemById::from(it),
        }
    }
}
pub struct UpdateItemStmt(&'static str, Option<tokio_postgres::Statement>);
pub fn update_item() -> UpdateItemStmt {
    UpdateItemStmt(
        "UPDATE items SET name = $1, price = $2, quantity = $3 WHERE id = $4",
        None,
    )
}
impl UpdateItemStmt {
    pub async fn prepare<'a, C: GenericClient>(
        mut self,
        client: &'a C,
    ) -> Result<Self, tokio_postgres::Error> {
        self.1 = Some(client.prepare(self.0).await?);
        Ok(self)
    }
    pub async fn bind<'c, 'a, 's, C: GenericClient, T1: crate::StringSql>(
        &'s self,
        client: &'c C,
        name: &'a T1,
        price: &'a i32,
        quantity: &'a i32,
        id: &'a i32,
    ) -> Result<u64, tokio_postgres::Error> {
        client.execute(self.0, &[name, price, quantity, id]).await
    }
}
impl<'a, C: GenericClient + Send + Sync, T1: crate::StringSql>
    crate::client::async_::Params<
        'a,
        'a,
        'a,
        UpdateItemParams<T1>,
        std::pin::Pin<
            Box<dyn futures::Future<Output = Result<u64, tokio_postgres::Error>> + Send + 'a>,
        >,
        C,
    > for UpdateItemStmt
{
    fn params(
        &'a self,
        client: &'a C,
        params: &'a UpdateItemParams<T1>,
    ) -> std::pin::Pin<
        Box<dyn futures::Future<Output = Result<u64, tokio_postgres::Error>> + Send + 'a>,
    > {
        Box::pin(self.bind(
            client,
            &params.name,
            &params.price,
            &params.quantity,
            &params.id,
        ))
    }
}
pub struct UserByIdStmt(&'static str, Option<tokio_postgres::Statement>);
pub fn user_by_id() -> UserByIdStmt {
    UserByIdStmt(
        "SELECT id, name, email, plan FROM users WHERE id = $1",
        None,
    )
}
impl UserByIdStmt {
    pub async fn prepare<'a, C: GenericClient>(
        mut self,
        client: &'a C,
    ) -> Result<Self, tokio_postgres::Error> {
        self.1 = Some(client.prepare(self.0).await?);
        Ok(self)
    }
    pub fn bind<'c, 'a, 's, C: GenericClient>(
        &'s self,
        client: &'c C,
        id: &'a i32,
    ) -> UserByIdQuery<'c, 'a, 's, C, UserById, 1> {
        UserByIdQuery {
            client,
            params: [id],
            query: self.0,
            cached: self.1.as_ref(),
            extractor:
                |row: &tokio_postgres::Row| -> Result<UserByIdBorrowed, tokio_postgres::Error> {
                    Ok(UserByIdBorrowed {
                        id: row.try_get(0)?,
                        name: row.try_get(1)?,
                        email: row.try_get(2)?,
                        plan: row.try_get(3)?,
                    })
                },
            mapper: |it| UserById::from(it),
        }
    }
}
