using System.Text.Json.Nodes;

namespace genhttp.Tests;

// The json profile's change to the document: every array, at every depth,
// reversed and then rotated right by k places (k modulo its length).
// With k = 1, [a, b, c, d] becomes [a, d, c, b]. Objects keep their members.
public static class JsonArrays
{

    // k is unsigned, so the sign is settled once by the caller (the binding of the
    // query parameter) and each array's k mod n is a single 32-bit division
    public static JsonNode? Reorder(JsonNode? node, uint k)
    {
        switch (node)
        {
            case JsonArray array:
                {
                    // taken out and put back: a node belongs to one parent at a time
                    var items = array.ToArray();
                    array.Clear();

                    var n = items.Length;

                    if (n == 0)
                    {
                        break;
                    }

                    var r = (int)(k % (uint)n);

                    // reversed and rotated right by r, the answer is items[r - 1] down to
                    // items[0], then wrapping around, items[n - 1] down to items[r]
                    for (var i = r - 1; i >= 0; i--)
                    {
                        array.Add(Reorder(items[i], k));
                    }

                    for (var i = n - 1; i >= r; i--)
                    {
                        array.Add(Reorder(items[i], k));
                    }

                    break;
                }
            case JsonObject obj:
                {
                    foreach (var (_, value) in obj)
                    {
                        Reorder(value, k);
                    }

                    break;
                }
        }

        return node;
    }

}
