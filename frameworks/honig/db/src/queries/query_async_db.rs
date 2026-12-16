// This file was generated with `cornucopia`. Do not modify.

#[derive(Clone, Copy, Debug)]
pub struct ItemsByPriceParams {
    pub min_price: i32,
    pub max_price: i32,
    pub row_limit: i64,
}
#[derive(Debug, Clone, PartialEq)]
pub struct ItemsByPrice {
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
pub struct ItemsByPriceBorrowed<'a> {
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
impl<'a> From<ItemsByPriceBorrowed<'a>> for ItemsByPrice {
    fn from(
        ItemsByPriceBorrowed {
            id,
            name,
            category,
            price,
            quantity,
            active,
            tags,
            rating_score,
            rating_count,
        }: ItemsByPriceBorrowed<'a>,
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
use crate::client::async_::GenericClient;
use futures::{self, StreamExt, TryStreamExt};
pub struct ItemsByPriceQuery<'c, 'a, 's, C: GenericClient, T, const N: usize> {
    client: &'c C,
    params: [&'a (dyn postgres_types::ToSql + Sync); N],
    query: &'static str,
    cached: Option<&'s tokio_postgres::Statement>,
    extractor: fn(&tokio_postgres::Row) -> Result<ItemsByPriceBorrowed, tokio_postgres::Error>,
    mapper: fn(ItemsByPriceBorrowed) -> T,
}
impl<'c, 'a, 's, C, T: 'c, const N: usize> ItemsByPriceQuery<'c, 'a, 's, C, T, N>
where
    C: GenericClient,
{
    pub fn map<R>(
        self,
        mapper: fn(ItemsByPriceBorrowed) -> R,
    ) -> ItemsByPriceQuery<'c, 'a, 's, C, R, N> {
        ItemsByPriceQuery {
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
pub struct ItemsByPriceStmt(&'static str, Option<tokio_postgres::Statement>);
pub fn items_by_price() -> ItemsByPriceStmt {
    ItemsByPriceStmt(
        "SELECT id, name, category, price, quantity, active, tags, rating_score, rating_count FROM items WHERE price BETWEEN $1 AND $2 LIMIT $3",
        None,
    )
}
impl ItemsByPriceStmt {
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
        min_price: &'a i32,
        max_price: &'a i32,
        row_limit: &'a i64,
    ) -> ItemsByPriceQuery<'c, 'a, 's, C, ItemsByPrice, 3> {
        ItemsByPriceQuery {
            client,
            params: [min_price, max_price, row_limit],
            query: self.0,
            cached: self.1.as_ref(),
            extractor:
                |row: &tokio_postgres::Row| -> Result<ItemsByPriceBorrowed, tokio_postgres::Error> {
                    Ok(ItemsByPriceBorrowed {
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
            mapper: |it| ItemsByPrice::from(it),
        }
    }
}
impl<'c, 'a, 's, C: GenericClient>
    crate::client::async_::Params<
        'c,
        'a,
        's,
        ItemsByPriceParams,
        ItemsByPriceQuery<'c, 'a, 's, C, ItemsByPrice, 3>,
        C,
    > for ItemsByPriceStmt
{
    fn params(
        &'s self,
        client: &'c C,
        params: &'a ItemsByPriceParams,
    ) -> ItemsByPriceQuery<'c, 'a, 's, C, ItemsByPrice, 3> {
        self.bind(
            client,
            &params.min_price,
            &params.max_price,
            &params.row_limit,
        )
    }
}
