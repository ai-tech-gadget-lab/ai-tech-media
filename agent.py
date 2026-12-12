import html
import json
import os
import re
from datetime import datetime, timezone, timedelta
import feedparser
import markdown
from google import genai
from google.genai import types
from pydantic import BaseModel

SITE_TITLE = "AI Tech & Gadget Lab"
SITE_DESCRIPTION = "最新テックニュースとおすすめガジェット・ツールを自動解説するメディア"
RSS_URL = "https://www.itmedia.co.jp/news/rss/2.0/news_bursts.xml"
AFFILIATE_SEARCH_BASE = "https://www.amazon.co.jp/s?k="

JST = timezone(timedelta(hours=9))


class ArticleSchema(BaseModel):
    title: str
    slug: str
    summary: str
    body_markdown: str
    product_keyword: str
    product_pitch: str


def load_memory(path: str = "memory.json") -> dict:
    if not os.path.exists(path):
        return {"articles": []}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_memory(data: dict, path: str = "memory.json") -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def fetch_rss_topics(rss_url: str, limit: int = 8) -> list[dict]:
    feed = feedparser.parse(rss_url)
    topics = []
    for entry in feed.entries[:limit]:
        topics.append({
            "title": entry.get("title", ""),
            "summary": entry.get("summary", "")[:250],
        })
    return topics


def sanitize_slug(slug: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\-]", "", slug.lower().strip().replace(" ", "-"))
    return cleaned if cleaned else fallback


def generate_article(topics: list[dict], past_titles: list[str]) -> ArticleSchema:
    client = genai.Client()
    prompt = f"""
    あなたは専門Webメディアの編集者兼ライターです。
    以下の最新ニュース一覧をヒントに、読者の検索ニーズが高く、関連製品やツールの導入検討につながる解説記事を1本作成してください。

    【厳守ルール】
    - 過去に作成した以下の記事とテーマが重複しないこと: {past_titles[-30:]}
    - 記事構成は「導入（読者の悩み）→ 技術・トレンドの分かりやすい解説 → 失敗しない選び方のポイント」とすること
    - 根拠のない価格や架空のスペック数値は書かないこと
    - slugは必ず半角英小文字とハイフンのみで構成すること

    【最新ニュース一覧】
    {json.dumps(topics, ensure_ascii=False)}
    """

    response = client.models.generate_content(
        
        contents=prompt,
        config=types.GenerateContentConfig(
            model="gemini-3.5-flash-lite",
            response_mime_type="application/json",
            response_schema=ArticleSchema,
            temperature=0.6,
        ),
    )
    return ArticleSchema.model_validate_json(response.text)


def render_html_page(title: str, body_html: str, is_index: bool = False) -> str:
    back_link = "" if is_index else '<p><a href="./index.html">← 記事一覧へ戻る</a></p>'
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(title)} | {html.escape(SITE_TITLE)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; line-height: 1.75; color: #222; max-width: 760px; margin: 0 auto; padding: 20px; background: #fafafa; }}
    header {{ border-bottom: 2px solid #111; padding-bottom: 12px; margin-bottom: 28px; }}
    header a {{ text-decoration: none; color: #111; font-weight: bold; font-size: 1.3rem; }}
    main {{ background: #fff; padding: 28px; border-radius: 8px; box-shadow: 0 1px 4px rgba(0,0,0,0.06); }}
    h1 {{ font-size: 1.6rem; line-height: 1.4; margin-top: 0; }}
    h2 {{ font-size: 1.25rem; border-left: 4px solid #0066cc; padding-left: 10px; margin-top: 2em; }}
    table {{ width: 100%; border-collapse: collapse; margin: 1.5em 0; }}
    th, td {{ border: 1px solid #ddd; padding: 10px; text-align: left; }}
    th {{ background: #f2f5f8; }}
    .cta-box {{ background: #f0f7ff; border: 1px solid #b3d7ff; border-radius: 8px; padding: 20px; margin-top: 32px; }}
    .cta-btn {{ display: inline-block; background: #0066cc; color: #fff; text-decoration: none; padding: 10px 20px; border-radius: 6px; font-weight: bold; margin-top: 10px; }}
    .card {{ border-bottom: 1px solid #eee; padding: 16px 0; }}
    .card:last-child {{ border-bottom: none; }}
    .meta {{ color: #666; font-size: 0.85rem; }}
    footer {{ text-align: center; color: #777; font-size: 0.8rem; margin-top: 40px; }}
  </style>
</head>
<body>
  <header><a href="./index.html">{html.escape(SITE_TITLE)}</a></header>
  <main>
    {back_link}
    {body_html}
  </main>
  <footer><p>※本サイトはAIを活用して最新情報を整理・発信しています。記事内にはプロモーションリンクが含まれる場合があります。</p></footer>
</body>
</html>"""


def build_site(articles: list[dict]) -> None:
    os.makedirs("docs", exist_ok=True)
    with open("docs/.nojekyll", "w", encoding="utf-8") as f:
        f.write("")

    cards_html = []
    for art in reversed(articles):
        cards_html.append(f"""
        <article class="card">
          <div class="meta">{html.escape(art['date'])}</div>
          <h2><a href="./{html.escape(art['slug'])}.html">{html.escape(art['title'])}</a></h2>
          <p>{html.escape(art['summary'])}</p>
        </article>
        """)

    index_body = f"<h1>最新記事一覧</h1><p>{html.escape(SITE_DESCRIPTION)}</p>" + "".join(cards_html)
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(render_html_page("ホーム", index_body, is_index=True))


def main():
    memory = load_memory()
    past_titles = [a["title"] for a in memory["articles"]]
    topics = fetch_rss_topics(RSS_URL)

    article = generate_article(topics, past_titles)
    now = datetime.now(JST)
    date_str = now.strftime("%Y-%m-%d")
    slug = sanitize_slug(article.slug, now.strftime("post-%Y%m%d%H%M"))

    existing_slugs = {a["slug"] for a in memory["articles"]}
    if slug in existing_slugs:
        slug = f"{slug}-{now.strftime('%H%M')}"

    os.makedirs("content", exist_ok=True)
    md_path = f"content/{slug}.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# {article.title}\n\n{article.body_markdown}\n")

    content_html = markdown.markdown(article.body_markdown, extensions=["tables", "fenced_code"])
    affiliate_url = f"{AFFILIATE_SEARCH_BASE}{html.escape(article.product_keyword)}"
    cta_html = f"""
    <div class="cta-box">
      <strong>関連アイテム・ツールをチェック</strong>
      <p>{html.escape(article.product_pitch)}</p>
      <a class="cta-btn" href="{affiliate_url}" target="_blank" rel="nofollow noopener">
        「{html.escape(article.product_keyword)}」の詳細を見る →
      </a>
    </div>
    """

    full_article_html = f"""
    <div class="meta">公開日: {date_str}</div>
    <h1>{html.escape(article.title)}</h1>
    {content_html}
    {cta_html}
    """

    os.makedirs("docs", exist_ok=True)
    with open(f"docs/{slug}.html", "w", encoding="utf-8") as f:
        f.write(render_html_page(article.title, full_article_html))

    memory["articles"].append({
        "date": date_str,
        "slug": slug,
        "title": article.title,
        "summary": article.summary,
    })
    save_memory(memory)
    build_site(memory["articles"])
    print(f"Published: {article.title} -> docs/{slug}.html")


if __name__ == "__main__":
    main()
