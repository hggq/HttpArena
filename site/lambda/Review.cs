// mcp/: the rules, for agents reviewing a pull request to HttpArena, over the Model Context
// Protocol (GenHTTP's Mcp module). With Claude Code:
//
//   claude mcp add --transport http http-arena https://http-arena.com/mcp
//
// The rules are the Knowledge Base. scripts/gen_leaderboard_data.py writes them into the site as
// rules.json: each rule page cut at its `##` headings, every profile's rules by type and mode with
// its contract and what validation checks, the /spec route's, the review procedure
// (add-framework/reviewing/), and what meta.json may hold. The publish workflow puts it online
// with the rest of the site. Nothing here holds a rule of its own, so a rule changes in the docs
// and reaches agents with the next publish, with no version of this lambda saved for it.
//
// The tools answer in Markdown, with each rule as the docs state it, under its id and the link
// that opens it on the site, so a review cites what an author reads. A page can bind only the
// entries running some profiles (rules_profiles), and a page of reference is listed rather than
// printed (rules_index). rules.json is read once per publish that changes it: the book is kept
// with the SHA-256 of the file it came from.
//
//   review_guide          the procedure: what a review reads, the checks in order, how findings are written
//   entry_rules(meta)     what an entry's meta.json declares, its problems and what to check, and every rule that binds it
//   profile(name)         one profile's rules by type and mode, its contract and its validation
//   rule(id)              one rule, a whole page or a profile's rules, by id or link
//   search_rules(query)   the rules and profile pages that hold every word of a query

using System.ComponentModel.DataAnnotations;

/// <summary>The rules as published. Spec is the /spec route's contract, which the compliance suites run against.</summary>
public sealed record Book(string Site, string Commit, RuleSection Review, RulePage[] Pages, ProfileRules[] Profiles, ProfileRules Spec, MetaFields Meta)
{
    /// <summary>Every profile, and the /spec route.</summary>
    public IEnumerable<ProfileRules> AllProfiles => Profiles.Append(Spec);

    /// <summary>A profile, or the /spec route, by its id or a link to its Implementation Guidelines or Validation page; null where there is none.</summary>
    public ProfileRules Find(string wanted)
    {
        var (page, _) = Split(wanted);

        return AllProfiles.FirstOrDefault(p => p.Id == wanted)
               ?? AllProfiles.FirstOrDefault(p => Split(p.Url).Page == page || (!string.IsNullOrEmpty(p.ValidationUrl) && Split(p.ValidationUrl).Page == page));
    }

    /// <summary>The link of a rule, by its id; null where the book has no such rule.</summary>
    public string LinkOf(string id) => Pages.SelectMany(p => p.Rules).FirstOrDefault(r => r.Id == id)?.Url;

    /// <summary>A link as the page it names and the anchor on it: the site's address, the slash before the anchor and a trailing slash all optional.</summary>
    public (string Page, string Anchor) Split(string link)
    {
        var text = link.Trim();

        if (text.StartsWith(Site, StringComparison.OrdinalIgnoreCase))
        {
            text = text[Site.Length..];
        }

        var hash = text.IndexOf('#');

        return ((hash >= 0 ? text[..hash] : text).TrimEnd('/'), hash >= 0 ? text[(hash + 1)..] : "");
    }
}

/// <summary>
/// A page of rules, and whom they bind: all, framework, standard, tuned, engine or infrastructure. Profiles, when it names
/// any, narrows that to the entries running one of them; Index marks a page of reference that entry_rules lists rather than prints.
/// </summary>
public sealed record RulePage(string Key, string Title, string Scope, string Url, string[] Profiles, bool Index, RuleSection[] Rules);

/// <summary>One rule: a `##` section of its page (or the text above the first), as Markdown.</summary>
public sealed record RuleSection(string Id, string Title, string Url, string Markdown);

/// <summary>A profile; New is a profile at weight 0 while it is new, which no composite counts yet.</summary>
public sealed record ProfileRules(string Id, string Label, string Blurb, string Category, string Family, string FamilyLabel, Scoring Scored, bool New, string Url,
                                  Dictionary<string, string> Rules, string Implementation, string ValidationUrl, string Validation);

/// <summary>Which leagues count a profile in their composite.</summary>
public sealed record Scoring(bool Framework, bool Engine, bool Infrastructure);

/// <summary>What meta.json may hold.</summary>
public sealed record MetaFields(string[] Types, string[] FrameworkTypes, string[] Modes, string[] Axes, string[] Spec, string[] Keys, string Url);

/// <summary>Something entry_rules says about a meta.json, and the id of the rule behind it, where one is.</summary>
public sealed record Finding(string Text, string Rule = null);

public static class Review
{
    private const string Instructions =
        "Rules for reviewing pull requests to HttpArena (github.com/http-arena/HttpArena) that add or change a benchmark entry. " +
        "Start with review_guide. Then call entry_rules with the entry's meta.json, and profile for each profile it subscribes to. " +
        "The rules are the docs published at http-arena.com: cite every finding by its rule's link. " +
        "Where the rules leave a case open, say so instead of deciding it. " +
        "Never write a slash followed by the word benchmark in a pull request comment: the repository starts a benchmark run on that text anywhere in a comment, " +
        "so quote the gRPC path benchmark.BenchmarkService/GetSum and the database URL without the slash in front.";

    public static IHandlerBuilder Create(SiteStore site)
        => Tools.Create()
                .Server("http-arena", "1.0.0", "HttpArena review rules")
                .Instructions(Instructions)
                .Add(new ReviewTools(new Rulebook(site)));
}

/// <summary>rules.json of the site online, read again when a publish changes what it holds.</summary>
public sealed class Rulebook(SiteStore site)
{
    private const string RulesFile = "rules.json";

    private static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.Web);

    private sealed record Loaded(string Sha256, Book Book);

    private volatile Loaded _loaded;

    public async ValueTask<Book> GetAsync()
    {
        var sha256 = site.Sha256Of(RulesFile) ?? throw NotOnline();

        if (_loaded is { } loaded && loaded.Sha256 == sha256)
        {
            return loaded.Book;
        }

        var file = await site.OpenAsync(RulesFile) ?? throw NotOnline();

        await using var content = await file.Resource.GetContentAsync();

        var book = await JsonSerializer.DeserializeAsync<Book>(content, Options)
                   ?? throw new ProviderException(ResponseStatus.ServiceUnavailable, "The site's rules.json is empty.");

        _loaded = new Loaded(sha256, book);

        return book;
    }

    private static ProviderException NotOnline() => new(ResponseStatus.ServiceUnavailable, "The rules are not online: the site published last has no rules.json.");
}

public sealed class ReviewTools(Rulebook rulebook)
{
    private const int MaxResults = 12;

    // a word's hits in a body count up to this many: a long page saying it often is no better a match
    private const int MaxBodyHits = 3;

    // the part of the review page written for people setting an agent up, which an agent already connected does not need
    private const string ForPeople = "\n## With an agent";

    [Tool(ReadOnly = true, Idempotent = true)]
    [Summary("How a pull request that adds or changes an HttpArena entry is reviewed: what to read, the checks in order, the signs worth a closer look, and how to write findings. Call it first.")]
    public async ValueTask<string> ReviewGuide()
    {
        var book = await rulebook.GetAsync();

        var procedure = book.Review.Markdown;
        var cut = procedure.IndexOf(ForPeople, StringComparison.Ordinal);

        var text = new StringBuilder();

        text.Append("# ").Append(book.Review.Title).Append("\n\n");
        text.Append("Source: ").Append(book.Review.Url).Append("\n\n");
        text.Append(cut >= 0 ? procedure[..cut].TrimEnd() : procedure).Append("\n\n");
        text.Append("---\n\nNext: entry_rules with the entry's meta.json, then profile for each profile in its tests.\n\n");

        return Footer(text, book);
    }

    [Tool(ReadOnly = true, Idempotent = true)]
    [Summary("Every rule that binds an entry, worked out from its meta.json: what it declares, the problems in the file and what else to check, the rules of its type and mode, and the rule of each profile it subscribes to.")]
    public async ValueTask<string> EntryRules([Summary("The entry's frameworks/<name>/meta.json, as it is in the pull request"), MaxLength(65536)] string meta)
    {
        var book = await rulebook.GetAsync();

        JsonDocument document;

        try
        {
            document = JsonDocument.Parse(meta);
        }
        catch (JsonException e)
        {
            throw new ProviderException(ResponseStatus.BadRequest, $"meta.json is not valid JSON: {e.Message}");
        }

        using (document)
        {
            if (document.RootElement.ValueKind != JsonValueKind.Object)
            {
                throw new ProviderException(ResponseStatus.BadRequest, "meta.json has to be a JSON object.");
            }

            var entry = Declared.Read(document.RootElement, book, out var problems, out var checks);

            var text = new StringBuilder();

            text.Append("# ").Append(entry.Name ?? "(no display_name)").Append(": the rules that bind it\n\n");
            text.Append(entry.Describe(book)).Append("\n\n");

            text.Append("## Problems in meta.json\n\n");

            if (problems.Count == 0)
            {
                text.Append("None in the file itself.\n\n");
            }
            else
            {
                AppendFindings(text, problems, book);
            }

            text.Append("## To check\n\n");
            text.Append("- Whether its type, mode and completeness fit the code: the first check of the review.\n");
            AppendFindings(text, checks, book);

            text.Append("## The rules of its type and mode\n\n");

            foreach (var page in book.Pages.Where(p => entry.IsBoundBy(p, book)))
            {
                text.Append("### ").Append(page.Title).Append(" (").Append(ScopeLabel(page.Scope)).Append(")\n\n");

                if (page.Index)
                {
                    // a page of reference: what it holds, to read where the review needs it
                    text.Append("Reference, read with rule(id) where the review needs it: ").Append(page.Url).Append("\n\n");

                    foreach (var rule in page.Rules)
                    {
                        text.Append("- `").Append(rule.Id).Append("`: ").Append(rule.Title).Append('\n');
                    }

                    text.Append('\n');
                    continue;
                }

                foreach (var rule in page.Rules)
                {
                    AppendRule(text, rule, 2);
                }
            }

            text.Append("## The rule of each profile\n\n");

            if (entry.Tests.Count == 0)
            {
                text.Append("It subscribes to no profile.\n\n");
            }

            foreach (var test in entry.Tests)
            {
                if (book.Profiles.FirstOrDefault(p => p.Id == test) is not { } profile)
                {
                    continue;
                }

                AppendBindingRule(text, profile, entry, book);

                if (entry.ScoringNote(profile, book) is { } note)
                {
                    text.Append(note).Append("\n\n");
                }
            }

            // h1 and h2 run their suites against /spec; h3 and ws need no route of the entry's
            if (entry.Spec.Any(s => s is "h1" or "h2"))
            {
                AppendBindingRule(text, book.Spec, entry, book);
            }

            return Footer(text, book);
        }
    }

    [Tool(ReadOnly = true, Idempotent = true)]
    [Summary("One test profile in full: its rules for each type and mode, its contract (endpoints, request and response, parameters) and what validation checks.")]
    public async ValueTask<string> Profile([Summary("The profile's id, as meta.json lists it in tests: json-tls, static-h2, async-db ... - or spec, for the /spec route the compliance suites run against"), MaxLength(512)] string name)
    {
        var book = await rulebook.GetAsync();

        var profile = book.Find(name.Trim())
                      ?? throw new ProviderException(ResponseStatus.NotFound, $"No profile '{name}'. The profiles: {string.Join(", ", book.Profiles.Select(p => p.Id))}, and spec for the /spec route.");

        var text = new StringBuilder();

        text.Append("# ").Append(profile.Label).Append(" (`").Append(profile.Id).Append("`), ").Append(profile.Category).Append("\n\n");
        text.Append(profile.Blurb).Append("\n\n");
        text.Append("Counted in the composite of: ").Append(Leagues(profile)).Append(".\n\n");

        text.Append("## Rules by type and mode\n\n");
        AppendTypeRules(text, profile);

        text.Append("## Implementation guidelines\n\n").Append(profile.Url).Append("\n\n").Append(profile.Implementation).Append("\n\n");

        if (!string.IsNullOrEmpty(profile.Validation))
        {
            text.Append("## Validation\n\n").Append(profile.ValidationUrl).Append("\n\n").Append(profile.Validation).Append("\n\n");
        }

        return Footer(text, book);
    }

    [Tool(ReadOnly = true, Idempotent = true)]
    [Summary("One rule in full, by the id the other tools give it (standard#use-framework-level-apis) or a link on this site. A page's key (standard, all-entries) gives the whole page; a profile's id, or a link to its pages, its rules by type and mode.")]
    public async ValueTask<string> Rule([Summary("A rule's id or link, a page's key, or a profile's id"), MaxLength(512)] string id)
    {
        var book = await rulebook.GetAsync();

        var wanted = id.Trim();

        if (wanted.Length == 0)
        {
            throw new ProviderException(ResponseStatus.BadRequest, "Give a rule's id or link, a page's key, or a profile's id.");
        }

        var text = new StringBuilder();

        if (wanted.Contains("://", StringComparison.Ordinal) || wanted.StartsWith('/'))
        {
            var (page, anchor) = book.Split(wanted);

            if (book.Pages.FirstOrDefault(p => book.Split(p.Url).Page == page) is { } rulePage)
            {
                if (rulePage.Rules.FirstOrDefault(r => anchor.Length > 0 && book.Split(r.Url).Anchor == anchor) is { } section)
                {
                    return AppendFound(text, rulePage, section, book);
                }

                return AppendPage(text, rulePage, book, anchor.Length > 0 ? $"It has no rule at #{anchor}, so here is the whole page.\n\n" : "");
            }

            if (book.Find(wanted) is { } linked)
            {
                return AppendProfile(text, linked, null, book);
            }
        }
        else
        {
            foreach (var page in book.Pages)
            {
                if (page.Key == wanted)
                {
                    return AppendPage(text, page, book, "");
                }

                if (page.Rules.FirstOrDefault(r => r.Id == wanted) is { } section)
                {
                    return AppendFound(text, page, section, book);
                }
            }

            var parts = wanted.Split('#', 2);

            if (book.Find(parts[0]) is { } profile)
            {
                return AppendProfile(text, profile, parts.Length == 2 ? parts[1] : null, book);
            }
        }

        var near = book.Pages.SelectMany(p => p.Rules)
                       .Where(r => r.Id.Contains(wanted, StringComparison.OrdinalIgnoreCase) || r.Title.Contains(wanted, StringComparison.OrdinalIgnoreCase))
                       .Take(5)
                       .Select(r => r.Id)
                       .ToList();

        throw new ProviderException(ResponseStatus.NotFound,
                                    $"No rule '{id}'. " + (near.Count > 0 ? $"Close: {string.Join(", ", near)}. " : "") +
                                    "Ids look like standard#use-framework-level-apis; search_rules finds rules by word.");
    }

    [Tool(ReadOnly = true, Idempotent = true)]
    [Summary("Finds the rules and profile pages that hold every word of a query (case ignored, each word as a word of its own or with a short ending), best matches first, each with its id and link.")]
    public async ValueTask<string> SearchRules([Summary("Words to look for, such as: cache static disk"), MaxLength(200)] string query)
    {
        var book = await rulebook.GetAsync();

        var words = query.ToLowerInvariant().Split((char[])null, StringSplitOptions.RemoveEmptyEntries).Distinct().ToArray();

        if (words.Length == 0)
        {
            throw new ProviderException(ResponseStatus.BadRequest, "Give at least one word to look for.");
        }

        // a profile page shared by two profiles (gRPC's) is one document, under the first of them
        var profiles = book.AllProfiles.GroupBy(p => p.Url).Select(g => g.First());

        var documents = book.Pages.SelectMany(p => p.Rules.Select(r => (Id: r.Id, r.Title, r.Url, Body: r.Markdown, How: "rule")))
                            .Concat(profiles.Select(p => (Id: p.Id, Title: p.Label + " profile", p.Url,
                                                          Body: string.Join("\n", p.Rules.Values) + "\n" + p.Implementation + "\n" + p.Validation, How: "profile")));

        var hits = documents.Select(d => (Document: d, Score: Score(d.Title, d.Body, words)))
                            .Where(h => h.Score > 0)
                            .OrderByDescending(h => h.Score)
                            .ThenBy(h => h.Document.Id, StringComparer.Ordinal)
                            .Take(MaxResults)
                            .ToList();

        var text = new StringBuilder();

        text.Append("# Rules matching \"").Append(query.Trim()).Append("\"\n\n");

        if (hits.Count == 0)
        {
            text.Append("Nothing holds every one of these words. Try fewer, or other words for the same thing.\n\n");
        }

        foreach (var (document, _) in hits)
        {
            text.Append("- `").Append(document.Id).Append("`: ").Append(document.Title).Append(", ").Append(document.Url).Append('\n');
            text.Append("  ").Append(Snippet(document.Body, words[0])).Append('\n');
            text.Append("  Read it with ").Append(document.How).Append("(\"").Append(document.Id).Append("\").\n");
        }

        text.Append('\n');

        return Footer(text, book);
    }

    /// <summary>Every word must be there, at the start of a word; a hit in the title counts ten, the body's count up to <see cref="MaxBodyHits"/>.</summary>
    private static int Score(string title, string body, string[] words)
    {
        var score = 0;

        foreach (var word in words)
        {
            var inTitle = Count(title, word);
            var inBody = Count(body, word);

            if (inTitle + inBody == 0)
            {
                return 0;
            }

            score += inTitle * 10 + Math.Min(inBody, MaxBodyHits);
        }

        return score;
    }

    /// <summary>How often the text holds the word as a word of its own, or with a short ending: "cache" counts in
    /// "caches" and "cached", "spec" in "/spec" but not in "specific".</summary>
    private static int Count(string text, string word)
    {
        const int MaxEnding = 3;

        var count = 0;

        for (var at = text.IndexOf(word, StringComparison.OrdinalIgnoreCase); at >= 0; at = text.IndexOf(word, at + word.Length, StringComparison.OrdinalIgnoreCase))
        {
            if (at > 0 && char.IsLetterOrDigit(text[at - 1]))
            {
                continue;
            }

            var end = at + word.Length;
            var ending = 0;

            while (end + ending < text.Length && char.IsLetterOrDigit(text[end + ending]) && ending <= MaxEnding)
            {
                ending++;
            }

            if (ending <= MaxEnding)
            {
                count++;
            }
        }

        return count;
    }

    private static string Snippet(string body, string word)
    {
        var at = Math.Max(body.IndexOf(word, StringComparison.OrdinalIgnoreCase), 0);
        var start = Math.Max(at - 80, 0);
        var length = Math.Min(220, body.Length - start);

        var snippet = body.Substring(start, length).ReplaceLineEndings(" ").Trim();

        return (start > 0 ? "..." : "") + snippet + (start + length < body.Length ? "..." : "");
    }

    private static void AppendFindings(StringBuilder text, List<Finding> findings, Book book)
    {
        foreach (var finding in findings)
        {
            text.Append("- ").Append(finding.Text);

            if (finding.Rule != null && book.LinkOf(finding.Rule) is { } link)
            {
                text.Append(" Rule: `").Append(finding.Rule).Append("`, ").Append(link);
            }

            text.Append('\n');
        }

        text.Append('\n');
    }

    private static string AppendPage(StringBuilder text, RulePage page, Book book, string note)
    {
        text.Append("# ").Append(page.Title).Append(" (").Append(ScopeLabel(page.Scope)).Append(")\n\n").Append(note);

        foreach (var rule in page.Rules)
        {
            AppendRule(text, rule);
        }

        return Footer(text, book);
    }

    private static string AppendFound(StringBuilder text, RulePage page, RuleSection section, Book book)
    {
        text.Append("From ").Append(page.Title).Append(" (").Append(ScopeLabel(page.Scope)).Append(")\n\n");

        AppendRule(text, section);

        return Footer(text, book);
    }

    /// <summary>A profile's rules: one of its box, where the key names one, else every rule of it.</summary>
    private static string AppendProfile(StringBuilder text, ProfileRules profile, string key, Book book)
    {
        text.Append("# ").Append(profile.Label).Append(" (`").Append(profile.Id).Append("`)\n\n").Append(profile.Url).Append("\n\n");

        if (key != null && profile.Rules.TryGetValue(key, out var rule))
        {
            text.Append("**").Append(Capitalize(key)).Append(":** ").Append(rule).Append("\n\n");
        }
        else
        {
            AppendTypeRules(text, profile);
        }

        text.Append("Its contract and what validation checks: profile(\"").Append(profile.Id).Append("\").\n\n");

        return Footer(text, book);
    }

    /// <summary>A profile's heading and the rule of its box that binds the entry, with a pointer to its contract.</summary>
    private static void AppendBindingRule(StringBuilder text, ProfileRules profile, Declared entry, Book book)
    {
        text.Append("### ").Append(profile.Label).Append(" (`").Append(profile.Id).Append("`)\n\n");
        text.Append(profile.Url).Append("\n\n");

        var key = entry.RuleKey(book);

        // a profile without an infrastructure rule binds infrastructure by its engine rule (infrastructure.md)
        var why = "";

        if (key == "infrastructure" && !profile.Rules.ContainsKey(key))
        {
            key = "engine";
            why = " (this profile has no infrastructure rule, so its engine rule binds)";
        }

        // a tuned entry's implementation is Standard's; its tuned rule adds only configuration (tuned.md)
        if (key == "tuned" && profile.Rules.TryGetValue("standard", out var implementation))
        {
            text.Append("**Standard (binds a tuned entry's implementation too):** ").Append(implementation).Append("\n\n");
            why = " (the configuration it may change)";
        }

        if (key != null && profile.Rules.TryGetValue(key, out var rule))
        {
            text.Append("**").Append(Capitalize(key)).Append(why).Append(":** ").Append(rule).Append("\n\n");
        }
        else
        {
            text.Append("This profile states no rule for ").Append(key ?? entry.Type ?? "this type").Append(" entries: the rules above still apply.\n\n");
        }

        text.Append("Its contract and what validation checks: profile(\"").Append(profile.Id).Append("\").\n\n");
    }

    /// <summary>A rule under its id and link; its headings pushed down by the levels it sits below.</summary>
    private static void AppendRule(StringBuilder text, RuleSection rule, int below = 0)
    {
        text.Append("---\n\n**Rule** `").Append(rule.Id).Append("`: ").Append(rule.Url).Append("\n\n");
        text.Append(below > 0 ? Demote(rule.Markdown, below) : rule.Markdown).Append("\n\n");
    }

    /// <summary>Every heading outside fenced code made smaller by the given levels, to h6 at most.</summary>
    private static string Demote(string markdown, int levels)
    {
        var lines = markdown.Split('\n');
        var fenced = false;

        for (var i = 0; i < lines.Length; i++)
        {
            if (lines[i].StartsWith("```", StringComparison.Ordinal))
            {
                fenced = !fenced;
            }
            else if (!fenced && lines[i].StartsWith('#'))
            {
                var depth = lines[i].TakeWhile(c => c == '#').Count();

                if (depth < lines[i].Length && lines[i][depth] == ' ')
                {
                    lines[i] = new string('#', Math.Min(depth + levels, 6)) + lines[i][depth..];
                }
            }
        }

        return string.Join('\n', lines);
    }

    private static void AppendTypeRules(StringBuilder text, ProfileRules profile)
    {
        foreach (var key in new[] { "standard", "tuned", "engine", "infrastructure" })
        {
            if (profile.Rules.TryGetValue(key, out var rule))
            {
                text.Append("**").Append(Capitalize(key)).Append(":** ").Append(rule).Append("\n\n");
            }
        }

        if (profile.Rules.Count == 0)
        {
            text.Append("The profile states no rules by type: the rules of each type and mode apply as they are.\n\n");
        }
    }

    private static string Leagues(ProfileRules profile)
    {
        var leagues = new List<string>();

        if (profile.Scored.Framework) leagues.Add("frameworks");
        if (profile.Scored.Engine) leagues.Add("engines");
        if (profile.Scored.Infrastructure) leagues.Add("infrastructure");

        if (leagues.Count == 0)
        {
            return "none (reference only)";
        }

        return profile.New ? $"none yet: it is new, at weight 0, and then counts for {string.Join(", ", leagues)}" : string.Join(", ", leagues);
    }

    private static string ScopeLabel(string scope) => scope switch
    {
        "all" => "every entry",
        "framework" => "framework entries",
        "standard" => "framework entries in standard mode",
        "tuned" => "framework entries in tuned mode",
        "engine" => "engine entries",
        "infrastructure" => "infrastructure entries",
        _ => scope
    };

    private static string Capitalize(string word) => word.Length == 0 ? word : char.ToUpperInvariant(word[0]) + word[1..];

    private static string Article(string word) => word.Length > 0 && "aeiou".Contains(char.ToLowerInvariant(word[0])) ? "an" : "a";

    private static string Footer(StringBuilder text, Book book)
    {
        text.Append("Rules as published from commit ").Append(book.Commit.Length > 12 ? book.Commit[..12] : book.Commit)
            .Append(" of github.com/http-arena/HttpArena, at ").Append(book.Site).Append("/docs/. Cite every finding by its rule's link.\n");

        return text.ToString();
    }
}

/// <summary>What an entry's meta.json declares, read leniently: whatever is wrong with the file becomes a finding.</summary>
public sealed class Declared
{
    private static readonly string[] Expected = ["display_name", "language", "engine", "description", "repo", "enabled", "tests", "maintainers"];

    public string Name { get; private set; }

    /// <summary>The type the rules read: as declared, emerging where none is given, null where it is not a string.</summary>
    public string Type { get; private set; }

    public string Mode { get; private set; }

    public string Language { get; private set; }

    public string Engine { get; private set; }

    public bool Enabled { get; private set; } = true;

    public List<string> Tests { get; } = [];

    public List<string> Spec { get; } = [];

    public static Declared Read(JsonElement root, Book book, out List<Finding> problems, out List<Finding> checks)
    {
        var entry = new Declared();

        problems = [];
        checks = [];

        var names = root.EnumerateObject().Select(p => p.Name).ToList();

        foreach (var name in names.Distinct().Where(n => !book.Meta.Keys.Contains(n)))
        {
            problems.Add(new($"`{name}` is not a field of meta.json.", "meta-json#fields"));
        }

        foreach (var twice in names.GroupBy(n => n).Where(g => g.Count() > 1))
        {
            problems.Add(new($"`{twice.Key}` appears {twice.Count()} times; the board reads the last, while a person reads the first.", "meta-json#fields"));
        }

        foreach (var key in Expected.Where(k => !root.TryGetProperty(k, out _)))
        {
            problems.Add(new($"`{key}` is missing.", "meta-json#fields"));
        }

        entry.Name = Text(root, "display_name", problems);
        entry.Language = Text(root, "language", problems);
        entry.Engine = Text(root, "engine", problems);
        entry.Mode = Text(root, "mode", problems);

        Text(root, "description", problems);
        Text(root, "repo", problems);

        if (!root.TryGetProperty("type", out _))
        {
            // the board ranks an entry without a type as emerging, so its rules are emerging's
            entry.Type = "emerging";
            problems.Add(new("`type` is not given, so the board reads it as emerging, and so do the rules below.", "implementation-rules#deciding-the-type"));
        }
        else
        {
            entry.Type = Text(root, "type", problems);

            if (entry.Type != null && !book.Meta.Types.Contains(entry.Type))
            {
                problems.Add(new($"`type` is \"{entry.Type}\", which is none of {string.Join(", ", book.Meta.Types)}: no league ranks it.", "implementation-rules#deciding-the-type"));
            }
        }

        var framework = entry.Type != null && book.Meta.FrameworkTypes.Contains(entry.Type);

        if (framework)
        {
            if (entry.Mode == null)
            {
                problems.Add(new("`mode` is missing: a framework entry declares \"standard\" or \"tuned\". The rules below read it as standard.", "frameworks#mode"));
            }
            else if (!book.Meta.Modes.Contains(entry.Mode))
            {
                problems.Add(new($"`mode` is \"{entry.Mode}\", which is neither \"standard\" nor \"tuned\". The rules below read it as standard.", "frameworks#mode"));
            }
        }
        else if (entry.Mode != null && entry.Type != null && book.Meta.Types.Contains(entry.Type))
        {
            problems.Add(new($"`mode` is for framework entries: {Article(entry.Type)} {entry.Type} entry leaves it out. Its type's rules apply whatever it says, but the board still reads it, and one marked tuned drops out of the standard rankings.", "meta-json#fields"));
        }

        if (root.TryGetProperty("enabled", out var enabled))
        {
            if (enabled.ValueKind is JsonValueKind.False)
            {
                entry.Enabled = false;
                checks.Add(new("`enabled` is false: the entry is not run, but results it already has stay on the board.", "meta-json#fields"));
            }
            else if (enabled.ValueKind is not JsonValueKind.True)
            {
                problems.Add(new("`enabled` has to be true or false.", "meta-json#fields"));
            }
        }

        entry.Tests.AddRange(List(root, "tests", problems));

        foreach (var test in entry.Tests.GroupBy(t => t).Where(g => g.Count() > 1))
        {
            problems.Add(new($"`tests` lists \"{test.Key}\" more than once.", "meta-json#available-test-profiles"));
        }

        foreach (var test in entry.Tests.Distinct().Where(t => book.Profiles.All(p => p.Id != t)))
        {
            problems.Add(new($"`tests` lists \"{test}\", which is no profile. The profiles: {string.Join(", ", book.Profiles.Select(p => p.Id))}.", "meta-json#available-test-profiles"));
        }

        var tests = entry.Tests.Where(t => book.Profiles.Any(p => p.Id == t)).Distinct().ToList();

        entry.Tests.Clear();
        entry.Tests.AddRange(tests);

        entry.Spec.AddRange(List(root, "spec", problems));

        foreach (var suite in entry.Spec.Where(s => !book.Meta.Spec.Contains(s)))
        {
            problems.Add(new($"`spec` lists \"{suite}\", which is none of {string.Join(", ", book.Meta.Spec)}.", "meta-json#fields"));
        }

        var families = tests.Select(t => book.Profiles.First(p => p.Id == t)).GroupBy(p => p.Family).ToList();
        var onlyWsOrGrpc = families.Count > 0 && families.All(f => f.Key is "ws" or "grpc");

        var hasCompleteness = root.TryGetProperty("completeness", out var completeness);

        if (hasCompleteness)
        {
            if (entry.Type != null && book.Meta.Types.Contains(entry.Type) && !framework)
            {
                problems.Add(new($"`completeness` is graded for framework entries only; {Article(entry.Type)} {entry.Type} entry leaves it out.", "completeness#declaring-it"));
            }
            else if (completeness.ValueKind != JsonValueKind.Object)
            {
                problems.Add(new("`completeness` has to be an object of axes, such as {\"middleware\": false}.", "completeness#declaring-it"));
            }
            else
            {
                foreach (var axis in completeness.EnumerateObject())
                {
                    if (!book.Meta.Axes.Contains(axis.Name))
                    {
                        problems.Add(new($"`completeness` has \"{axis.Name}\", which is none of {string.Join(", ", book.Meta.Axes)}.", "completeness#declaring-it"));
                    }
                    else if (axis.Value.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                    {
                        problems.Add(new($"`completeness.{axis.Name}` has to be true or false.", "completeness#declaring-it"));
                    }
                }

                if (onlyWsOrGrpc)
                {
                    problems.Add(new("`completeness` is given, but the entry runs only WebSocket or gRPC profiles, where the factor never applies: leave it out.", "completeness#declaring-it"));
                }
            }
        }
        else if (framework && families.Count > 0 && !onlyWsOrGrpc)
        {
            problems.Add(new("`completeness` is missing: a framework entry that runs any profile outside the WebSocket and gRPC boards declares it. Unassessed, it keeps its whole score.", "completeness#declaring-it"));
        }

        if (framework)
        {
            // a new framework entry runs every profile its league scores in each family it enters (frameworks/_index.md, Coverage)
            foreach (var family in families)
            {
                var scored = book.Profiles.Where(p => p.Family == family.Key && p.Scored.Framework && !p.New).Select(p => p.Id).ToList();
                var missing = scored.Where(p => !tests.Contains(p)).ToList();

                if (missing.Count > 0)
                {
                    problems.Add(new($"`tests` enters the {family.First().FamilyLabel} family without {string.Join(", ", missing)}. The family counts {string.Join(", ", scored)} for frameworks: a new framework entry runs every one, with a result on each, counted over every directory that shares its display_name, or it is an engine. An entry already on the board that covers less is accepted as it is for now.", "frameworks#coverage"));
                }
            }

            if (hasCompleteness && completeness.ValueKind == JsonValueKind.Object)
            {
                var undone = new[] { "routing", "request", "response" }.Where(a => completeness.TryGetProperty(a, out var v) && v.ValueKind == JsonValueKind.False).ToList();

                if (undone.Count > 0)
                {
                    checks.Add(new($"`completeness` says {string.Join(", ", undone)} is not done: check that the server does it at all. One that leaves routing, request parsing or response building to the application is an engine, not a framework.", "frameworks"));
                }
            }

            if (entry.Type is "flagship" or "emerging")
            {
                checks.Add(new($"The tier: the pull request gives public evidence of production use by people beyond the framework's authors. A new entry without it is experimental.", "frameworks#tiers"));
            }
        }

        if (Owner(root) is { } owner && root.TryGetProperty("maintainers", out var named) && named.ValueKind == JsonValueKind.Array &&
            named.EnumerateArray().Any(m => m.ValueKind == JsonValueKind.String && string.Equals(m.GetString(), owner, StringComparison.OrdinalIgnoreCase)))
        {
            checks.Add(new($"`maintainers` includes {owner}, who owns `repo`: the framework's own author submits it. Settings documented only lately, and libraries the framework recommends, deserve a closer look.",
                           entry.IsBoundBy("standard", book) ? "standard#settings-must-be-production-documented" : null));
        }

        if (root.TryGetProperty("maintainers", out var maintainers) && (maintainers.ValueKind != JsonValueKind.Array || maintainers.GetArrayLength() == 0))
        {
            checks.Add(new("`maintainers` names nobody: a pull request that changes the entry notifies no one.", "meta-json#fields"));
        }

        return entry;
    }

    public string Describe(Book book)
    {
        var what = Type switch
        {
            null => "An entry of no valid type",
            _ when book.Meta.FrameworkTypes.Contains(Type) => $"{Capital(Article(Type))} {Type} framework entry in {(Mode is "tuned" ? "tuned" : "standard")} mode",
            _ => $"{Capital(Article(Type))} {Type} entry"
        };

        var on = string.Join(" on ", new[] { Language, Engine }.Where(s => !string.IsNullOrEmpty(s)));

        return what + (on.Length > 0 ? $", {on}" : "") + $". It subscribes to {Tests.Count} profile{(Tests.Count == 1 ? "" : "s")}" +
               (Tests.Count > 0 ? $": {string.Join(", ", Tests)}" : "") + "." +
               (Enabled ? "" : " It is disabled.");
    }

    /// <summary>Whether a page binds the entry: by its scope, and where it names profiles, only an entry running one of them.</summary>
    public bool IsBoundBy(RulePage page, Book book)
        => IsBoundBy(page.Scope, book) && (page.Profiles is not { Length: > 0 } || page.Profiles.Any(Tests.Contains));

    /// <summary>Whether the rules of a scope bind the entry. A framework without a valid mode is read as standard; the
    /// Standard rules bind a tuned entry too, but for the few its own page relaxes.</summary>
    public bool IsBoundBy(string scope, Book book)
    {
        var framework = Type != null && book.Meta.FrameworkTypes.Contains(Type);

        return scope switch
        {
            "all" => true,
            "framework" => framework,
            "standard" => framework,
            "tuned" => framework && Mode == "tuned",
            "engine" => Type == "engine",
            "infrastructure" => Type == "infrastructure",
            _ => false
        };
    }

    /// <summary>Which rule of a profile's box binds the entry: its mode for a framework, else its type.</summary>
    public string RuleKey(Book book)
    {
        if (Type != null && book.Meta.FrameworkTypes.Contains(Type))
        {
            return Mode == "tuned" ? "tuned" : "standard";
        }

        return Type is "engine" or "infrastructure" ? Type : null;
    }

    /// <summary>Why a profile the entry runs does not count in its composite, null where it does.</summary>
    public string ScoringNote(ProfileRules profile, Book book)
    {
        var counted = Type switch
        {
            null => false,
            _ when book.Meta.FrameworkTypes.Contains(Type) => profile.Scored.Framework,
            "engine" => profile.Scored.Engine,
            "infrastructure" => profile.Scored.Infrastructure,
            _ => false
        };

        if (!counted)
        {
            return "Not counted in this entry's composite: the profile is reference only for its league.";
        }

        return profile.New ? "Not counted yet: the profile is new, at weight 0, and counts once its weight is set." : null;
    }

    /// <summary>The owner of a github.com `repo`, null for anything else.</summary>
    private static string Owner(JsonElement root)
    {
        if (!root.TryGetProperty("repo", out var repo) || repo.ValueKind != JsonValueKind.String)
        {
            return null;
        }

        var url = repo.GetString() ?? "";
        var at = url.IndexOf("github.com/", StringComparison.OrdinalIgnoreCase);

        if (at < 0)
        {
            return null;
        }

        var rest = url[(at + "github.com/".Length)..];
        var slash = rest.IndexOf('/');

        return slash > 0 ? rest[..slash] : null;
    }

    private static string Article(string word) => word.Length > 0 && "aeiou".Contains(char.ToLowerInvariant(word[0])) ? "an" : "a";

    private static string Capital(string word) => word.Length == 0 ? word : char.ToUpperInvariant(word[0]) + word[1..];

    private static string Text(JsonElement root, string key, List<Finding> problems)
    {
        if (!root.TryGetProperty(key, out var value))
        {
            return null;
        }

        if (value.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(value.GetString()))
        {
            problems.Add(new($"`{key}` has to be a string that is not empty.", "meta-json#fields"));
            return null;
        }

        return value.GetString();
    }

    private static List<string> List(JsonElement root, string key, List<Finding> problems)
    {
        var list = new List<string>();

        if (!root.TryGetProperty(key, out var value))
        {
            return list;
        }

        if (value.ValueKind != JsonValueKind.Array)
        {
            problems.Add(new($"`{key}` has to be a list of strings.", "meta-json#fields"));
            return list;
        }

        foreach (var item in value.EnumerateArray())
        {
            if (item.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(item.GetString()))
            {
                list.Add(item.GetString());
            }
            else
            {
                problems.Add(new($"`{key}` holds {item.ValueKind.ToString().ToLowerInvariant()} where a name belongs.", "meta-json#fields"));
            }
        }

        return list;
    }
}
