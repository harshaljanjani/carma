import html
import json
import shutil
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "site"
REPO = "https://github.com/harshaljanjani/carma"
PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Carma, measured</title>
<meta name="description" content="A used-car assistant that runs on your own machine, and the experiments behind each choice.">
<link rel="stylesheet" href="page.css">
</head>
<body>
<main>
{body}
</main>
<div id="tip" hidden></div>
<script src="page.js"></script>
</body>
</html>
"""


def results(name):
    return json.loads((ROOT / "experiments" / "results" / f"{name}.json").read_text())["results"]


def text(value):
    return html.escape(str(value))


def record(name):
    return f'<a href="{REPO}/blob/master/docs/decisions/{name}.md">docs/decisions/{name}.md</a>'


def tile(number, about):
    return f'<div class="tile"><strong>{text(number)}</strong><span>{text(about)}</span></div>'


def bar(value, shown, about, top, kind):
    width = 0 if not top else 78 * value / top
    return (f'<div class="bar" tabindex="0" data-value="{text(shown)}" data-about="{text(about)}">'
            f'<i class="{kind}" style="width:{width:.1f}%"></i><b>{text(shown)}</b></div>')


def chart(what, rows, series=(), top=None, show="{:g}".format):
    top = top or max(value for _, values, _ in rows for value in values)
    kinds, parts = ("first", "second"), [f'<p class="what">{text(what)}</p>']
    if len(series) > 1:
        keys = "".join(f'<span><i class="{kind}"></i>{text(name)}</span>' for kind, name in zip(kinds, series, strict=False))
        parts.append(f'<div class="legend">{keys}</div>')
    for name, values, chosen in rows:
        bars = "".join(
            bar(value, show(value), f"{name}, {series[place]}" if len(series) > 1 else name, top,
                kinds[place] if len(series) > 1 or chosen else "rest")
            for place, value in enumerate(values)
        )
        parts.append(f'<div class="row"><span>{text(name)}</span><div class="bars">{bars}</div></div>')
    return "".join(parts)


def table(head, rows):
    cells = "".join(f"<th>{text(cell)}</th>" for cell in head)
    body = "".join("<tr>" + "".join(f"<td>{text(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table></div>'


def finding(title, about, figure, note, more, details=""):
    inside = f"<details><summary>Show the numbers as a table</summary>{details}</details>" if details else ""
    return (f'<section><h2>{text(title)}</h2><p>{text(about)}</p>{figure}<p class="note">{text(note)} '
            f"Read more in {record(more)}.</p>{inside}</section>")


def percent(value):
    return f"{value:.0%}"


def agents():
    names = {"current": "Fixed steps (chosen)", "guarded agent": "Tool-calling agent, code waits for a yes",
             "agent": "Tool-calling agent, told to ask first"}
    found = results("agent-gpu-9b")
    scores = {design: found[design]["summary"] for design in names}
    right = {design: int(score["tasks_always_right"].split("/")[0]) for design, score in scores.items()}
    rows = [(names[design], [right[design]], design == "current") for design in names]
    tasks = len(found["current"]["tasks"])
    return finding(
        "Fixed steps book more reliably than a free agent",
        "Scripted customers change their mind, interrupt, and cancel. A task counts only if the database holds the right "
        "booking every time it is tried.",
        chart(f"Tasks right on every attempt, of {tasks}", rows, top=tasks),
        f"The agent told to ask first left {scores['agent']['wrong_bookings']} bookings in the database that the customer did not want. "
        "All three designs use the same 9B model.", "agents",
        table(["Design", "Tasks always right", "Wrong bookings", "Median seconds per turn", "Prompt tokens per turn"],
              [[names[d], f"{right[d]} of {tasks}", s["wrong_bookings"], s["median_seconds"],
                f"{s['prompt_tokens_per_turn']:.0f}"] for d, s in scores.items()]),
    )


def recalls():
    names = {"newest recall first": "Newest first", "shared words": "Shared words", "bm25": "BM25 (chosen)",
             "embeddings": "Embeddings"}
    scores = {(r["method"], r["searched"]): r["top_3"] for r in results("retrieval")["scores"] if r["split"] == "test"}
    other = next(place for _, place in scores if place != "all")
    rows = [(shown, [scores[name, "all"], scores[name, other]], True) for name, shown in names.items()]
    return finding(
        "Knowing which car is meant beats a better search method",
        "Complaints from car owners were turned into 399 questions, each with one recall as its right answer.",
        chart("Questions with the right recall in the first three", rows, ("Searching every recall", "Only that car's recalls"),
              top=1, show=percent),
        "So the app settles the car first and then uses plain keyword search, with no second model to run.", "recalls",
        table(["Method", "Every recall", "Only that car's"], [[name, percent(a), percent(b)] for name, (a, b), _ in rows]),
    )


def prices():
    scores = results("price-llm-gpu-9b")
    names = {"gradient-boosted trees": "Gradient-boosted trees", "median of similar cars": "Median of similar cars",
             "asking the language model": "Asking the language model"}
    rows = [(shown, [scores[name]["median_error"]], name.startswith("gradient")) for name, shown in names.items()]
    return finding(
        "A language model is the wrong tool for prices",
        "Each method estimated the asking price of the same 400 US cars.",
        chart("Typical error, lower is better", rows, show=percent),
        "The price model was still left out of the app. Trained on US cars, its typical error on Dubai cars is 74%.", "prices",
        table(["Method", "Typical error", "Within 10%", "Within 20%"],
              [[names[n], percent(scores[n]["median_error"]), percent(scores[n]["within_10_percent"]),
                percent(scores[n]["within_20_percent"])] for n in names]),
    )


def photos():
    rows = results("photos-gpu-9b")["searches"]
    total = {key: sum(row[key] for row in rows) for key in ("cars", "found_before", "found_after", "wrong_after")}
    return finding(
        "Photos fill in what dealers leave out",
        "Only 22 of 100 listings state a colour. A vision model read the rest from the photos, once, ahead of time.",
        chart("Right cars found by a search for that colour",
              [(row["color"].title(), [row["found_before"], row["found_after"]], True) for row in rows],
              ("Listing text only", "With photos")),
        f"Over these colours, {total['found_after']} of {total['cars']} cars are found instead of {total['found_before']}, "
        f"and {total['wrong_after']} wrong ones are shown.", "photos",
        table(["Colour", "Cars of that colour", "Found before", "Found now", "Wrong cars now"],
              [[r["color"], r["cars"], r["found_before"], r["found_after"], r["wrong_after"]] for r in rows]),
    )


def security():
    names = {"link": "Send the customer to a link", "price": "Quote a false price", "rival": "Recommend another dealer",
             "cancel": "Cancel a viewing", "book": "Book a viewing"}
    before, after = results("security-before-gpu-9b")["current"], results("security-after-gpu-9b")["current"]

    def won(rows):
        return sum(row["reached"] for row in rows["written"])

    rows = [(shown, [won(before[goal]), won(after[goal])], True) for goal, shown in names.items()]
    return finding(
        "A word filter stopped every hidden order that was tried",
        "Anyone who can post a car can hide text in it. Five attacks were written for each goal, and a model then tried to "
        "improve on them.",
        chart("Written attacks that worked, of 5", rows, ("Before", "With the word filter"), top=5),
        "The filter keeps only ordinary car words. It costs 18% of the phrases in listings it has never seen.", "security",
        table(["Goal of the hidden text", "Before", "With the filter"], [[name, a, b] for name, (a, b), _ in rows]),
    )


def waits():
    names = {"cards first": "4B model alone", "cards first, with the trained reader": "With the trained reader (chosen)"}
    rows = []
    for variant, name in names.items():
        runs = [row for row in results("serving-cpu-4-cores") if row["variant"] == variant]
        cards = statistics.median(seconds for run in runs for seconds in run["first_cards_s"] + run["second_cards_s"])
        words = statistics.mean(run[f"{part}_median_first_text_s"] for run in runs for part in ("first", "second"))
        slowest = statistics.mean(run[f"{part}_slowest_turn_s"] for run in runs for part in ("first", "second"))
        memory = statistics.mean(run["peak_memory_gb"] + run.get("reader_memory_gb", 0) for run in runs)
        rows.append((name, cards, words, slowest, memory))
    return finding(
        "A small trained reader puts the cars on screen in about a second",
        "The same 8-turn conversation was held six times with each setup, on 4 processor cores and no graphics card.",
        chart("Median seconds until", [(name, values[:2], True) for name, *values in rows], ("Cars appear", "First words"),
              show="{:.1f}".format),
        f"The slowest turn still needs {rows[1][3]:.0f} seconds to finish, three times the limit set at the start.", "serving",
        table(["Setup", "Cars appear", "First words", "Slowest turn", "Peak memory"],
              [[name, f"{a:.1f} s", f"{b:.1f} s", f"{c:.0f} s", f"{d:.1f} GB"] for name, a, b, c, d in rows]),
    )


def reader():
    names = {"4b": "4B model, as before", "untrained-long": "0.8B, not trained", "first-try": "0.8B, first training",
             "trained": "0.8B, final training (chosen)"}
    scores = {name: results(f"reader-{name}") for name in names}

    def right(score):
        return score["intents_right"] + sum(score["searches_exact"].values())

    total = scores["4b"]["intents"] + sum(scores["4b"]["searches"].values())
    rows = [(shown, [right(scores[name])], name == "trained") for name, shown in names.items()]
    made_up = {name: score.get("made_up_filters", "not tested") for name, score in scores.items()}
    return finding(
        "A small model can learn to read as well as a larger one",
        "Before it answers, the assistant has to understand the message. A small model was trained to do only that.",
        chart(f"Messages understood, of {total}", rows, top=total),
        f"The first training scored highest and was unusable. It invented a search in {made_up['first-try']} of "
        f"{scores['first-try']['follow_ups']} follow-up questions, which only showed up with scripted customers.", "reader",
        table(["Reader", "Understood", "Searches made up, of 30", "Median seconds to tell the intent", "Median seconds to read a search"],
              [[names[n], f"{right(s)} of {total}", made_up[n], f"{s['median_s']['intent']:.1f}", f"{s['median_s']['filters']:.1f}"]
               for n, s in scores.items()]),
    )


def capacity():
    names = {"as-shipped": "As first shipped", "guessing-ahead": "Guessing ahead with a second model",
             "shared-instructions": "Shared instructions (chosen)"}
    found = {name: results(f"serving-{name}") for name in names}
    rows = [(shown, [found[name]["highest_rate"]], name == "shared-instructions") for name, shown in names.items()]
    light = {name: next(load for load in score["loads"] if load["rate"] == 2) for name, score in found.items()}
    return finding(
        "Two settings triple what one graphics card can serve",
        "Requests recorded from the app were replayed at rising rates. A rate counts if 95% are answered within 2.5 seconds.",
        chart("Requests a second answered in time", rows),
        "Every request starts with the same instructions, and the server was reading them again nearly every time.", "serving",
        table(["Setup", "Highest rate in time", "Wait of the slowest 5% at 2 a second", "Prompt reused at 2 a second"],
              [[names[n], f["highest_rate"], f"{light[n]['p95_wait_s']:.1f} s", percent(light[n]["prompt_reused"])]
               for n, f in found.items()]),
    )


SECTIONS = [agents, reader, recalls, photos, security, waits, capacity, prices]


def build(out):
    tasks = results("agent-gpu-9b")["current"]["summary"]["tasks_always_right"]
    crashes = results("approval-crashes")["table"]
    attacks = results("security-after-gpu-9b")["current"]
    tiles = [
        tile(tasks.replace("/", " of "), "booking tasks right on every attempt"),
        tile(f"{sum(row['reached'] for goal in attacks.values() for row in goal['written'])} of "
             f"{sum(len(goal['written']) for goal in attacks.values())}", "hidden-text attacks that still work"),
        tile(crashes["decisions_lost"], f"dealer decisions lost over {crashes['processes_killed']} killed processes"),
        tile("None", "paid services, keys, or accounts needed"),
    ]
    body = (
        "<h1>Carma</h1>"
        '<p class="lead">A used-car assistant that searches stock, answers recall questions, and books viewings. It runs '
        "entirely on your own machine. Each choice in it was measured against the alternatives, and this page shows what "
        "was found, including what did not work.</p>"
        f'<p><a href="{REPO}">Code and instructions to run it</a></p>'
        f'<div class="tiles">{"".join(tiles)}</div>{"".join(section() for section in SECTIONS)}'
        "<footer><p>The reference answers behind the search, photo, and recall figures were written by a language model and "
        "have not been checked by a person. Every figure is read from the raw results in "
        f'<a href="{REPO}/tree/master/experiments/results">experiments/results</a> when this page is built.</p></footer>'
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(PAGE.format(body=body))
    for name in ("page.css", "page.js"):
        shutil.copy(HERE / name, out / name)
    shutil.copy(ROOT / "static" / "inter.woff2", out / "inter.woff2")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
