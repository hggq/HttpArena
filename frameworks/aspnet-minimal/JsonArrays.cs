using System.Text.Json.Nodes;

// The json profile's change to the document: every array in it, at every
// depth, reversed and then rotated right by k places (k modulo its length).
// With k = 1, [a, b, c, d] becomes [a, d, c, b]. Objects keep their members.
static class JsonArrays
{
    public static void Reorder(JsonNode? node, long k)
    {
        switch (node)
        {
            case JsonArray array:
                // Taken out and put back: a JsonNode belongs to one parent at a time
                var items = new JsonNode?[array.Count];
                for (var i = 0; i < items.Length; i++)
                {
                    items[i] = array[i];
                }
                array.Clear();
                foreach (var item in items)
                {
                    Reorder(item, k);
                }
                var n = items.Length;
                var r = n > 0 ? (int)(k % n) : 0;
                for (var j = 0; j < n; j++)
                {
                    // reversed, then its last r moved to the front
                    var fromReversed = j < r ? n - r + j : j - r;
                    array.Add(items[n - 1 - fromReversed]);
                }
                break;
            case JsonObject obj:
                foreach (var (_, value) in obj)
                {
                    Reorder(value, k);
                }
                break;
        }
    }
}
