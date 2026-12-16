from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import make_pipeline
from sklearn.naive_bayes import MultinomialNB
from sklearn.decomposition import TruncatedSVD
from sklearn.metrics.pairwise import cosine_similarity

examples = {
    "Finance": [
        "invoice payment receipt bill tax",
        "budget revenue expenses payroll money cash cost",
        "bank balance salary transaction financial report",
    ],
    "Study": [
        "university lecture homework course student notes",
        "exam study assignment education semester plan dsa algorithms llm rag revision",
        "research paper science thesis learning",
    ],
    "Work": [
        "project roadmap meeting team client report presentation deadline",
        "design product marketing launch business",
        "resume experience skills job career interview",
    ],
    "Code": [
        "python javascript sql function class import",
        "server database software engineering code",
        "api deployment system architecture git docker",
    ],
}
docs = [s for values in examples.values() for s in values]
model = make_pipeline(TfidfVectorizer(), MultinomialNB()).fit(
    docs, [k for k in examples for _ in examples[k]]
)


def classify(name, body):
    ext = name.lower().split(".")[-1]
    if ext in "png jpg jpeg webp gif".split():
        return "Images"
    if ext in "mp4 mp3 wav mov".split():
        return "Media"
    if ext in "py js ts java cpp go rs".split():
        return "Code"
    sample = name.replace("_", " ").replace("-", " ") + " " + body[:6000]
    if "study plan" in sample[: len(name)].lower():
        return "Study"
    return (
        str(model.predict([sample])[0]) if model[0].transform([sample]).nnz else "Other"
    )


def rank(q, items):
    corpus = docs + [i["name"] + " " + i["body"] + " " + i["category"] for i in items]
    x = TfidfVectorizer(token_pattern=r"(?u)\b\w+\b").fit_transform(corpus + [q])
    z = TruncatedSVD(
        n_components=min(18, len(corpus) - 1), random_state=1
    ).fit_transform(x)
    scores = cosine_similarity(z[-1:], z[len(docs) : -1])[0]
    for i, s in zip(items, scores):
        i["score"] = float(s) + 2 * (
            q.lower() in (i["name"] + " " + i["body"] + " " + i["category"]).lower()
        )
    return sorted([i for i in items if i["score"] > 0.27], key=lambda i: -i["score"])


def passages(body, q=""):
    import re

    lines = [
        l.strip()[:500]
        for l in re.split(r"\n+|(?<=[.!?])\s+", body)
        if len(l.strip()) > 3
    ][:400]
    if not lines:
        return []
    vec = TfidfVectorizer(stop_words="english")
    try:
        x = vec.fit_transform(lines)
    except ValueError:
        return [] if q else lines[:3]
    scores = cosine_similarity(x, vec.transform([q]) if q else x.mean(axis=0).A).ravel()
    best = [i for i in scores.argsort()[::-1] if scores[i] > 0][:3]
    return [lines[i] for i in sorted(best)]
