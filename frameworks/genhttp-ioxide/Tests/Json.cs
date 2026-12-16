using System.Text.Json;
using System.Text.Json.Nodes;

using GenHTTP.Api.Content;
using GenHTTP.Api.Protocol;
using GenHTTP.Modules.Reflection;
using GenHTTP.Modules.Webservices;

namespace genhttp.Tests;

public class Json
{
    private static readonly List<DatasetItem>? DatasetItems = LoadItems();

    private static List<DatasetItem>? LoadItems()
    {
        var jsonOptions = new JsonSerializerOptions
        {
            PropertyNameCaseInsensitive = true,
            PropertyNamingPolicy = JsonNamingPolicy.CamelCase
        };

        var datasetPath = Environment.GetEnvironmentVariable("DATASET_PATH") ?? "/data/dataset.json";

        if (File.Exists(datasetPath))
        {
            return JsonSerializer.Deserialize<List<DatasetItem>>(File.ReadAllText(datasetPath), jsonOptions);
        }

        return null;
    }

    // POST /json?k=<k> (the json profile): any document in, every array reordered by k
    [ResourceMethod(Method.Post)]
    public JsonNode? Reorder(JsonNode body, uint k) => JsonArrays.Reorder(body, k);

    [ResourceMethod(":count")]
    public ListWithCount<ProcessedItem> Compute(int count, int m = 1)
    {
        if (DatasetItems == null)
        {
            throw new ProviderException(ResponseStatus.InternalServerError, "No dataset");
        }

        if (count > DatasetItems.Count) count = DatasetItems.Count;
        if (count < 0) count = 0;

        var processed = new List<ProcessedItem>(count);

        for (var i = 0; i < count; i++)
        {
            var d = DatasetItems[i];

            processed.Add(new ProcessedItem
            {
                Id = d.Id, Name = d.Name, Category = d.Category,
                Price = d.Price, Quantity = d.Quantity, Active = d.Active,
                Tags = d.Tags, Rating = d.Rating,
                Total = d.Price * d.Quantity * m
            });
        }

        return new(processed);
    }

}
