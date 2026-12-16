import base64
import html
import json
import os
import re
import secrets
import smtplib
import string
import sys
import time
import urllib.parse
from datetime import datetime, timezone, timedelta
from email.mime.text import MIMEText
import feedparser
import markdown
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from google import genai
from google.genai import types
from pydantic import BaseModel

SITE_TITLE = "AI Tech & Gadget Lab"
SITE_DESCRIPTION = "暮らしと学びを少し豊かにする、最新AIトレンド＆注目ガジェット解説メディア"
REPO_OWNER = "ai-tech-gadget-lab"
REPO_NAME = "ai-tech-media"

SOURCES = {
    "ITmedia 最新ニュース": "https://www.itmedia.co.jp/news/rss/2.0/news_bursts.xml",
    "Googleトレンド 急上昇ワード(日本)": "https://trends.google.co.jp/trending/rss?geo=JP",
    "はてなブックマーク 総合人気": "https://b.hatena.ne.jp/hotentry.rss",
    "NHK 主要ニュース": "https://www.nhk.or.jp/rss/news/cat0.xml",
    "NHK 科学・文化": "https://www.nhk.or.jp/rss/news/cat3.xml",
    "NHK ビジネス・経済": "https://www.nhk.or.jp/rss/news/cat5.xml",
    "BBC News 世界トップ": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "BBC News テクノロジー": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "The Verge 海外テック": "https://www.theverge.com/rss/index.xml",
    "Hacker News 海外エンジニア注目": "https://hnrss.org/frontpage",
    "NHK 経済ニュース": "https://www3.nhk.or.jp/rss/news/cat5.xml",
    "Yahoo!ニュース 経済主要": "https://news.yahoo.co.jp/rss/topics/business.xml",
    "Yahoo!ニュース 経済総合": "https://news.yahoo.co.jp/rss/categories/business.xml",
    "東洋経済オンライン": "https://toyokeizai.net/list/feed/rss",
    "ITmedia ビジネスオンライン": "https://rss.itmedia.co.jp/rss/2.0/business.xml",
    "Business Insider 海外ビジネス": "https://feeds.businessinsider.com/custom/all",
    "The Economist 世界経済": "https://www.economist.com/latest/rss.xml",
}

AMAZON_SEARCH_BASE = "https://www.amazon.co.jp/s?k="
RAKUTEN_SEARCH_BASE = "https://search.rakuten.co.jp/search/mall/"
JST = timezone(timedelta(hours=9))


class SourceRef(BaseModel):
    source_name: str
    title: str
    url: str


class ProductItem(BaseModel):
    name: str
    badge: str
    item_type: str = "product"
    is_physical: bool = True
    official_url: str = ""
    target_user: str
    price_guide: str
    features: list[str]
    pitch: str
    search_keyword: str


class ArticleSchema(BaseModel):
    title: str
    slug: str
    category: str
    summary: str
    takeaways: list[str]
    body_markdown: str
    products: list[ProductItem]
    trend_analysis: str
    referenced_sources: list[SourceRef]


def load_json(path: str, default: dict) -> dict:
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(data: dict, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def encrypt_text(plaintext: str, password: str) -> dict:
    salt = os.urandom(16)
    iv = os.urandom(12)
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=120000,
    )
    key = kdf.derive(password.encode("utf-8"))
    aesgcm = AESGCM(key)
    ct = aesgcm.encrypt(iv, plaintext.encode("utf-8"), None)
    return {
        "salt": base64.b64encode(salt).decode("ascii"),
        "iv": base64.b64encode(iv).decode("ascii"),
        "ct": base64.b64encode(ct).decode("ascii"),
    }


def decrypt_text(enc_obj: dict, password: str) -> str:
    salt = base64.b64decode(enc_obj["salt"])
    iv = base64.b64decode(enc_obj["iv"])
    ct = base64.b64decode(enc_obj["ct"])
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=120000,
    )
    key = kdf.derive(password.encode("utf-8"))
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(iv, ct, None).decode("utf-8")


def generate_random_otp(length: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def send_otp_email(otp: str, issued_at: str) -> None:
    gmail_user = os.environ.get("GMAIL_USER", "").strip()
    gmail_app_pw = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    admin_email = os.environ.get("ADMIN_EMAIL", "").strip() or gmail_user

    if not gmail_user or not gmail_app_pw or not admin_email:
        print("Warning: Gmail SMTP secrets are not configured; skipping email.")
        return

    body = (
        f"【{SITE_TITLE}】管理者ワンタイムパスワード発行通知\n\n"
        f"新しい管理画面ログイン用ワンタイムパスワードが発行されました。\n\n"
        f"■ ワンタイムパスワード（16桁）:\n"
        f"{otp}\n\n"
        f"■ 発行日時: {issued_at}\n"
        f"■ 管理画面URL: https://{REPO_OWNER}.github.io/{REPO_NAME}/admin.html\n\n"
        f"※このパスワードは次回再発行されるまで有効です。第三者には絶対に共有しないでください。"
    )
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = f"【{SITE_TITLE}】管理者ログイン用ワンタイムパスワード"
    msg["From"] = gmail_user
    msg["To"] = admin_email

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(gmail_user, gmail_app_pw)
        server.send_message(msg)
    print(f"Sent OTP email to {admin_email}")


def get_or_rotate_otp(force_new: bool = False) -> str:
    master_pw = os.environ.get("MASTER_PASSWORD", "").strip()
    if not master_pw:
        raise RuntimeError("MASTER_PASSWORD secret is not set.")

    state_path = "admin_state.enc"
    if not force_new and os.path.exists(state_path):
        try:
            enc_state = load_json(state_path, {})
            state = json.loads(decrypt_text(enc_state, master_pw))
            if state.get("current_otp"):
                return state["current_otp"]
        except Exception:
            pass

    new_otp = generate_random_otp(16)
    issued_at = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
    enc_state = encrypt_text(
        json.dumps({"current_otp": new_otp, "issued_at": issued_at}),
        master_pw,
    )
    save_json(enc_state, state_path)
    send_otp_email(new_otp, issued_at)
    return new_otp


def fetch_all_trends_and_news(limit_per_source: int = 8) -> dict[str, list[dict]]:
    collected = {}
    for label, url in SOURCES.items():
        try:
            feed = feedparser.parse(url)
            items = []
            for entry in feed.entries[:limit_per_source]:
                items.append({
                    "source_name": label,
                    "title": entry.get("title", ""),
                    "url": entry.get("link", ""),
                    "summary": re.sub(r"<[^>]+>", "", entry.get("summary", ""))[:200],
                })
            collected[label] = items
        except Exception:
            collected[label] = []
    return collected


def sanitize_slug(slug: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\-]", "", slug.lower().strip().replace(" ", "-"))
    return cleaned if cleaned else fallback


def generate_article(
    collected_data: dict[str, list[dict]],
    past_titles: list[str],
    config: dict,
) -> ArticleSchema:
    client = genai.Client()
    topic_request = config.get("topic_request", "最新AIツールやガジェットを分かりやすく解説してください。")
    raw_count = config.get("product_count", -1)
    if str(raw_count) == "auto" or int(raw_count) < 0:
        product_count = -1
    else:
        product_count = max(0, min(10, int(raw_count)))

    product_policy = config.get("product_policy", "メリットと注意点を分かりやすく整理してください。")

    if product_count == 0:
        product_order_text = "- 記事内で紹介するおすすめ商品の数: 0個（今回は商品・サービスの紹介やランキングは一切行わず、純粋なニュース解説・コラム記事として執筆すること）"
        product_rule_text = "- productsは必ず空のリスト [] にすること（商品・サービスは1つも入れないこと）"
    elif product_count == -1:
        product_order_text = "- 記事内で紹介するおすすめ商品・注目企業の数: 記事のテーマやニュース内容に合わせてAIが自動判断すること（ガジェット・AIツール・効率化なら3〜5個の商品/サービス、経済・株式・企業特集なら3〜5社の注目企業・銘柄を紹介し、純粋な社会ニュースやコラムなど紹介が不自然なテーマなら0個にして紹介しないこと）"
        product_rule_text = "- productsは、記事のテーマに合う場合のみ3〜5個入れ、不要な場合は空のリスト [] にすること。種別に応じて item_type を必ず設定すること：①実物の商品・家電・書籍なら item_type='product', is_physical=true ②AI有料プラン・サブスク・アプリなど無形サービスなら item_type='service', is_physical=false ③注目企業・おすすめ銘柄なら item_type='stock', is_physical=false とし、nameには『企業名（証券コード）』、price_guideには『市場区分・注目テーマ（※具体的な株価数値は書かないこと）』を入れ、その時の経済状況・市場の注目度・社会貢献度（ESG・環境や社会課題解決への取り組み）の3点を踏まえて選定すること。official_urlには公式サイトやIRページのURLを入れること"
    else:
        product_order_text = f"- 記事内で紹介するおすすめ商品・注目企業の数: 必ず {product_count} 個作成すること（1位から順にランキング・比較しやすい構成にする）"
        product_rule_text = f"- productsには、記事のテーマに関連する製品・サービス・注目企業を {product_count} 個入れること。種別に応じて item_type を必ず設定すること：①実物の商品・家電・書籍なら item_type='product', is_physical=true ②AI有料プラン・サブスク・アプリなど無形サービスなら item_type='service', is_physical=false ③注目企業・おすすめ銘柄なら item_type='stock', is_physical=false とし、nameには『企業名（証券コード）』、price_guideには『市場区分・注目テーマ（※具体的な株価数値は書かないこと）』を入れ、その時の経済状況・市場の注目度・社会貢献度（ESG・環境や社会課題解決への取り組み）の3点を踏まえて選定すること。official_urlには公式サイトやIRページのURLを入れること"

    prompt = f"""
    あなたは温かみのある語り口で読者に寄り添う専門Webメディアの編集長兼トレンドアナリストです。
    以下の「ITニュース」「Googleトレンド」「SNS注目記事」を分析し、世間の関心と最新テック情報を掛け合わせた解説記事を1本作成してください。

    【編集長（サイト管理者）からの特別オーダー・最優先事項】
    - 記事テーマ・書き方のリクエスト: {topic_request}
    {product_order_text}
    - 商品紹介の方針: {product_policy}

    【厳守ルール】
    - 過去に作成した以下の記事とテーマが重複しないこと: {past_titles[-40:]}
    - categoryは「AI活用」「ガジェット」「効率化ツール」「最新テック」「経済・注目企業」「ライフハック」「世界・ビジネス」「学び・知識」のいずれか1つを選ぶこと
    - takeawaysは「この記事でわかること」として3つの簡潔な箇条書き（各35文字以内）にすること
    - body_markdownは「導入（読者の悩み・背景）→ 技術・トレンドの分かりやすい解説 → 失敗しない選び方・活用のポイント」の構成で、見出しには ## と ### を使うこと
    {product_rule_text}
    - slugは必ず半角英小文字とハイフンのみで構成すること
    - trend_analysisには「世の中の人が今何を求めていて、なぜこのテーマ・商品を選んだか」を120〜500文字でまとめること
    - referenced_sourcesには、実際に参考にした項目（2〜4件）を、与えられたデータの source_name / title / url を正確にそのまま転記して入れること（架空のURLは禁止）
    
    【収集したニュース・世の中のトレンドデータ】
    {json.dumps(collected_data, ensure_ascii=False)}
    """
    models_to_try = ["gemini-3.5-flash-lite", "gemini-2.5-flash"]
    last_err = None
    for model_name in models_to_try:
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=ArticleSchema,
                        temperature=0.6,
                    ),
                )
                return ArticleSchema.model_validate_json(response.text)
            except Exception as e:
                last_err = e
                print(f"[{model_name}] attempt {attempt + 1} failed: {e}")
                time.sleep(5 * (attempt + 1))
    raise last_err
    


def inject_toc_and_ids(raw_html: str) -> str:
    headings = []

    def replace_h2(match):
        inner = match.group(1)
        plain = re.sub(r"<[^>]+>", "", inner).strip()
        sec_id = f"sec-{len(headings) + 1}"
        headings.append((sec_id, plain))
        return f'<h2 id="{sec_id}">{inner}</h2>'

    updated_html = re.sub(r"<h2>(.*?)</h2>", replace_h2, raw_html, flags=re.DOTALL)
    if len(headings) < 2:
        return updated_html

    items = "".join(
        f'<li><a href="#{sec_id}">{html.escape(text)}</a></li>'
        for sec_id, text in headings
    )
    toc_box = f"""
    <nav class="toc-box">
      <div class="toc-title">📑 この記事の目次</div>
      <ol>{items}</ol>
    </nav>
    """
    return toc_box + updated_html


def render_html_page(title: str, body_html: str, is_index: bool = False) -> str:
    hero_html = ""
    if is_index:
        hero_html = f"""
        <section class="hero">
          <div class="hero-inner">
            <span class="hero-badge">WARM TECH &amp; AI JOURNAL</span>
            <h1>{html.escape(SITE_TITLE)}</h1>
            <p>{html.escape(SITE_DESCRIPTION)}</p>
          </div>
        </section>
        """
    back_link = "" if is_index else '<p class="back-nav"><a href="./index.html">← 記事一覧へ戻る</a></p>'
    container_class = "container-wide" if is_index else "container-article"

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(title)} | {html.escape(SITE_TITLE)}</title>
  <style>
    :root {{
      --bg: #faf6f0;
      --surface: #fffdf9;
      --espresso: #3c2a21;
      --brown-sub: #6f5e53;
      --terracotta: #d97742;
      --terracotta-dark: #b85d2b;
      --cream-box: #f5ede1;
      --border: #e7dccb;
    }}
    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Hiragino Kaku Gothic ProN", "Yu Gothic", sans-serif;
      line-height: 1.85;
      color: var(--espresso);
      background: var(--bg);
      margin: 0;
    }}
    header {{
      background: var(--espresso);
      color: #fffdf9;
      padding: 14px 20px;
      border-bottom: 1px solid rgba(255,255,255,0.08);
    }}
    .header-inner {{
      max-width: 960px;
      margin: 0 auto;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    header a {{
      text-decoration: none;
      color: #fffdf9;
      font-weight: 700;
      font-size: 1.15rem;
      letter-spacing: 0.02em;
    }}
    .admin-link {{
      font-size: 0.8rem !important;
      background: rgba(255,255,255,0.12);
      padding: 5px 12px;
      border-radius: 999px;
      font-weight: 500 !important;
    }}
    .hero {{
      background: linear-gradient(135deg, #4a3525 0%, #6b4c35 55%, #8c5a3c 100%);
      color: #fffdf9;
      padding: 46px 20px;
      margin-bottom: 28px;
    }}
    .hero-inner {{ max-width: 960px; margin: 0 auto; }}
    .hero-badge {{
      display: inline-block;
      background: rgba(254, 243, 199, 0.2);
      color: #fde68a;
      border: 1px solid rgba(253, 230, 138, 0.4);
      font-size: 0.72rem;
      font-weight: 700;
      padding: 3px 12px;
      border-radius: 999px;
      letter-spacing: 0.06em;
    }}
    .hero h1 {{ font-size: 1.85rem; margin: 12px 0 8px; line-height: 1.35; }}
    .hero p {{ color: #f3e8d8; margin: 0; font-size: 0.95rem; }}
    .container-wide {{ max-width: 960px; margin: 0 auto; padding: 0 20px 44px; }}
    .container-article {{ max-width: 820px; margin: 28px auto; padding: 0 16px 44px; }}
    .section-heading {{ font-size: 1.2rem; font-weight: 700; margin: 0 0 16px; color: var(--espresso); }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
      gap: 20px;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 22px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      box-shadow: 0 4px 14px rgba(60, 42, 33, 0.05);
      transition: transform 0.15s ease, box-shadow 0.15s ease;
    }}
    .card:hover {{ transform: translateY(-2px); box-shadow: 0 10px 24px rgba(60, 42, 33, 0.09); }}
    .card-top {{ display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }}
    .tag {{
      display: inline-block;
      background: #fae6d8;
      color: var(--terracotta-dark);
      font-size: 0.75rem;
      font-weight: 700;
      padding: 2px 10px;
      border-radius: 999px;
    }}
    .tag-sub {{
      display: inline-block;
      background: #fef3c7;
      color: #9a5b13;
      font-size: 0.74rem;
      font-weight: 700;
      padding: 2px 9px;
      border-radius: 999px;
    }}
    .meta {{ color: var(--brown-sub); font-size: 0.82rem; }}
    .card h2 {{ font-size: 1.12rem; line-height: 1.45; margin: 0 0 10px; border: none; padding: 0; }}
    .card h2 a {{ text-decoration: none; color: var(--espresso); }}
    .card h2 a:hover {{ color: var(--terracotta); }}
    .card p {{ color: var(--brown-sub); font-size: 0.9rem; margin: 0 0 14px; line-height: 1.65; }}
    .card-footer {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-top: 1px solid var(--border);
      padding-top: 12px;
      font-size: 0.82rem;
      color: var(--brown-sub);
    }}
    .read-more {{ font-size: 0.85rem; font-weight: 700; color: var(--terracotta); text-decoration: none; }}
    .article-paper {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 32px 26px;
      box-shadow: 0 4px 16px rgba(60, 42, 33, 0.05);
    }}
    .back-nav {{ margin-top: 0; font-size: 0.9rem; }}
    .back-nav a {{ color: var(--brown-sub); text-decoration: none; }}
    .article-paper h1 {{ font-size: 1.65rem; line-height: 1.4; margin: 10px 0 18px; color: var(--espresso); }}
    .article-paper h2 {{
      font-size: 1.25rem;
      color: var(--espresso);
      background: var(--cream-box);
      border-left: 5px solid var(--terracotta);
      padding: 8px 14px;
      border-radius: 0 10px 10px 0;
      margin-top: 2.2em;
    }}
    .takeaways-box {{
      background: #fff8eb;
      border: 1px solid #f3d9a4;
      border-radius: 12px;
      padding: 18px 20px;
      margin: 20px 0;
    }}
    .takeaways-title {{ font-weight: 700; color: #9a5b13; font-size: 0.95rem; margin-bottom: 8px; }}
    .takeaways-box ul {{ margin: 0; padding-left: 20px; }}
    .takeaways-box li {{ margin-bottom: 4px; font-size: 0.93rem; }}
    .toc-box {{
      background: var(--cream-box);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px 20px;
      margin: 22px 0 28px;
    }}
    .toc-title {{ font-weight: 700; font-size: 0.92rem; color: var(--espresso); margin-bottom: 8px; }}
    .toc-box ol {{ margin: 0; padding-left: 20px; }}
    .toc-box li {{ margin-bottom: 4px; font-size: 0.9rem; }}
    .toc-box a {{ color: var(--terracotta-dark); text-decoration: none; }}
    .products-section {{
      margin-top: 38px;
      padding-top: 24px;
      border-top: 2px dashed var(--border);
    }}
    .comp-table-wrap {{ overflow-x: auto; margin: 16px 0 26px; }}
    .comp-table {{
      width: 100%; border-collapse: collapse; font-size: 0.86rem;
      background: #fff; border: 1px solid var(--border);
    }}
    .comp-table th {{ background: var(--espresso); color: #fffdf9; padding: 10px; text-align: left; }}
    .comp-table td {{ border-bottom: 1px solid var(--border); padding: 9px 10px; }}
    .comp-table a {{ color: var(--terracotta-dark); font-weight: 700; text-decoration: none; }}
    .product-card {{
      background: #fff9f2;
      border: 1px solid #ecc9ab;
      border-radius: 14px;
      padding: 20px;
      margin-bottom: 18px;
    }}
    .product-rank {{
      display: inline-block;
      background: var(--espresso);
      color: #fde68a;
      font-size: 0.75rem;
      font-weight: 700;
      padding: 2px 10px;
      border-radius: 999px;
      margin-right: 6px;
    }}
    .product-badge {{
      display: inline-block;
      background: var(--terracotta);
      color: #fff;
      font-size: 0.74rem;
      font-weight: 700;
      padding: 2px 10px;
      border-radius: 999px;
    }}
    .product-title {{ font-size: 1.12rem; font-weight: 700; margin: 8px 0 4px; color: var(--espresso); }}
    .product-price {{ font-size: 0.84rem; color: var(--brown-sub); margin-bottom: 10px; }}
    .product-features {{ margin: 8px 0 12px; padding-left: 20px; font-size: 0.9rem; }}
    .product-pitch {{ font-size: 0.92rem; background: #fff; padding: 10px 14px; border-radius: 8px; border: 1px solid var(--border); }}
    .btn-row {{ display: flex; gap: 10px; flex-wrap: wrap; margin-top: 14px; }}
    .btn-amazon {{
      flex: 1; min-width: 170px; text-align: center;
      background: #e67e22; color: #fff; text-decoration: none;
      padding: 11px 16px; border-radius: 10px; font-weight: 700; font-size: 0.9rem;
    }}
    .btn-rakuten {{
      flex: 1; min-width: 170px; text-align: center;
      background: #c0392b; color: #fff; text-decoration: none;
      padding: 11px 16px; border-radius: 10px; font-weight: 700; font-size: 0.9rem;
    }}
    .engage-box {{
      margin-top: 32px;
      background: var(--cream-box);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 20px;
    }}
    .like-btn {{
      background: #fff;
      border: 1px solid #e5b89b;
      color: var(--terracotta-dark);
      padding: 9px 18px;
      border-radius: 999px;
      font-weight: 700;
      cursor: pointer;
      font-size: 0.92rem;
    }}
    .like-btn.liked {{ background: var(--terracotta); color: #fff; border-color: var(--terracotta); }}
    .comment-form {{ margin-top: 16px; display: flex; flex-direction: column; gap: 8px; }}
    .comment-form input, .comment-form textarea {{
      width: 100%; padding: 10px 12px; border-radius: 8px;
      border: 1px solid var(--border); background: #fff; font-family: inherit; font-size: 0.9rem;
    }}
    .comment-submit {{
      align-self: flex-start; background: var(--espresso); color: #fff;
      border: none; padding: 9px 18px; border-radius: 8px; font-weight: 700; cursor: pointer;
    }}
    .comment-item {{
      background: #fff; border: 1px solid var(--border); border-radius: 10px;
      padding: 12px 14px; margin-top: 10px; font-size: 0.9rem;
    }}
    footer {{
      text-align: center;
      color: var(--brown-sub);
      font-size: 0.8rem;
      padding: 24px 20px 40px;
      border-top: 1px solid var(--border);
    }}
  </style>
</head>
<body>
  <header>
    <div class="header-inner">
      <a href="./index.html">☕ {html.escape(SITE_TITLE)}</a>
      <a href="./admin.html" class="admin-link">🔒 管理者</a>
    </div>
  </header>
  {hero_html}
  <main class="{container_class}">
    {back_link}
    {body_html}
  </main>
  <footer><p>※本サイトはAIを活用して最新情報を整理・発信しています。記事内にはプロモーションリンクが含まれる場合があります。</p></footer>
</body>
</html>"""


def render_article_html(art: dict) -> str:
    slug = art["slug"]
    md_path = f"content/{slug}.md"
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            raw_md = f.read()
        raw_md = re.sub(r"^#\s+.*?\n+", "", raw_md, count=1)
    else:
        raw_md = art.get("summary", "")

    content_html = markdown.markdown(raw_md, extensions=["tables", "fenced_code"])
    content_html = inject_toc_and_ids(content_html)

    category = html.escape(art.get("category", "最新テック"))
    date_str = html.escape(art.get("date", ""))
    takeaways = art.get("takeaways", [])
    takeaways_html = ""
    if takeaways:
        li_items = "".join(f"<li>{html.escape(t)}</li>" for t in takeaways)
        takeaways_html = f"""
        <div class="takeaways-box">
          <div class="takeaways-title">💡 この記事でわかること</div>
          <ul>{li_items}</ul>
        </div>
        """

    products = art.get("products", [])
    if not products and art.get("product_keyword"):
        products = [{
            "name": art.get("product_keyword", "おすすめツール"),
            "badge": "編集部ピックアップ",
            "target_user": "効率重視の方",
            "price_guide": "ストアで確認",
            "features": ["最新トレンドに対応", "導入しやすい人気モデル"],
            "pitch": art.get("product_pitch", ""),
            "search_keyword": art.get("product_keyword", ""),
        }]

    table_rows = []
    products_cards = []
    for idx, p in enumerate(products, start=1):
        kw = p.get("search_keyword", p.get("name", ""))
        amz_url = f"{AMAZON_SEARCH_BASE}{html.escape(kw)}"
        rkt_url = f"{RAKUTEN_SEARCH_BASE}{html.escape(kw)}/"
        feats = "".join(f"<li>{html.escape(ft)}</li>" for ft in p.get("features", []))
        rank_label = f"👑 第{idx}位" if idx <= 3 else f"第{idx}位"
        target = p.get("target_user", "幅広くおすすめ")
        price = p.get("price_guide", "ストアで確認")

        table_rows.append(f"""
        <tr>
          <td><strong>{rank_label}</strong></td>
          <td><a href="#prod-{idx}">{html.escape(p.get('name', ''))}</a></td>
          <td>{html.escape(target)}</td>
          <td>{html.escape(price)}</td>
        </tr>
        """)


        item_type = (p.get('item_type') or 'product').strip().lower()
        raw_physical = p.get('is_physical', True)
        name_and_price = f"{p.get('name', '')} {price} {p.get('badge', '')}".lower()
        non_physical_words = ["サブスク", "プラン", "月額", "年額", "会員", "サービス", "アプリ", "クラウド", "chatgpt", "gemini", "claude", "マネーフォワード"]
        stock_words = ["証券", "東証", "プライム", "グロース", "スタンダード", "nasdaq", "nyse", "銘柄", "株式", "ホールディングス", "hd"]

        if item_type == "stock" or any(w in name_and_price for w in stock_words):
            item_type = "stock"
            is_physical = False
        elif any(w in name_and_price for w in non_physical_words):
            is_physical = False
        else:
            is_physical = bool(raw_physical)

        raw_url = (p.get('official_url') or '').strip()
        if raw_url.startswith('http://') or raw_url.startswith('https://'):
            site_url = html.escape(raw_url)
        else:
            site_url = f"https://www.google.com/search?q={urllib.parse.quote(p.get('name', '') + ' 公式 IR')}"

        if item_type == "stock":
            finance_url = f"https://finance.yahoo.co.jp/search/?query={urllib.parse.quote(p.get('search_keyword') or p.get('name', ''))}"
            meta_label = f"市場・テーマ: {html.escape(price)} / 注目ポイント: {html.escape(target)}"
            btn_html = f"""<div class="btn-row">
              <a class="btn-amazon" style="background:#0f766e;" href="{site_url}" target="_blank" rel="noopener">🏢 企業・IR公式サイト</a>
              <a class="btn-rakuten" style="background:#2563eb;" href="{finance_url}" target="_blank" rel="noopener">📈 株価・企業情報を見る</a>
            </div>"""
        elif is_physical:
            meta_label = f"目安価格帯: {html.escape(price)} / おすすめ対象: {html.escape(target)}"
            btn_html = f"""<div class="btn-row">
              <a class="btn-amazon" href="{amz_url}" target="_blank" rel="nofollow noopener">Amazonで検索</a>
              <a class="btn-rakuten" href="{rkt_url}" target="_blank" rel="nofollow noopener">楽天市場で検索</a>
            </div>"""
        else:
            meta_label = f"目安料金: {html.escape(price)} / おすすめ対象: {html.escape(target)}"
            btn_html = f"""<div class="btn-row">
              <a class="btn-amazon" style="background:#2563eb;" href="{site_url}" target="_blank" rel="noopener">🌐 公式サイト・詳細を見る</a>
            </div>"""

        products_cards.append(f"""
        <div class="product-card" id="prod-{idx}">
          <div>
            <span class="product-rank">{rank_label}</span>
            <span class="product-badge">{html.escape(p.get('badge', 'おすすめ'))}</span>
          </div>
          <div class="product-title">{html.escape(p.get('name', ''))}</div>
          <div class="product-price">{meta_label}</div>
          <ul class="product-features">{feats}</ul>
          <div class="product-pitch">{html.escape(p.get('pitch', ''))}</div>
          {btn_html}
        </div>
        """)

    products_html = ""
    if products_cards:
        comp_table = ""
        if len(products_cards) >= 2:
            comp_table = f"""
            <div class="comp-table-wrap">
              <table class="comp-table">
                <thead>
                  <tr><th>順位</th><th>アイテム・ツール名</th><th>こんな人におすすめ</th><th>目安価格</th></tr>
                </thead>
                <tbody>{''.join(table_rows)}</tbody>
              </table>
            </div>
            """
        products_html = f"""
        <section class="products-section">
          <h3>📌 注目アイテム・関連企業 {len(products_cards)}選</h3>
          {comp_table}
          {''.join(products_cards)}
        </section>
        """
        has_stock = any((p.get('item_type') or '').lower() == 'stock' for p in products)
        if has_stock:
            products_html += """
            <div style="margin-top:16px;padding:12px 16px;background:#f8fafc;border-left:4px solid #64748b;font-size:12px;color:#475569;line-height:1.6;">
              ※本記事は公開ニュースや市場トレンドをもとにした企業分析・情報提供を目的としており、特定の株式・有価証券の売買や投資を推奨するものではありません。投資に関する最終決定はご自身の判断と責任において行ってください。
            </div>
            """
          

    safe_slug = html.escape(slug)
    engage_html = f"""
    <section class="engage-box" data-slug="{safe_slug}">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
        <button id="likeBtn" class="like-btn" onclick="toggleLike()">❤️ いいね！ <span id="likeCount">0</span></button>
        <span class="meta">👁️ 閲覧数: <strong id="viewCount">1</strong>回</span>
      </div>
      <div class="comment-form">
        <strong style="font-size:0.95rem;margin-top:8px;">💬 読者コメントを投稿する</strong>
        <input type="text" id="cName" placeholder="お名前（省略時は「通りすがりの読者」）">
        <textarea id="cBody" rows="2" placeholder="記事の感想や質問を書いてみましょう"></textarea>
        <button class="comment-submit" onclick="addComment()">コメントを送信</button>
      </div>
      <div id="commentList"></div>
    </section>
    <script>
      const SLUG = "{safe_slug}";
      const KEY = "media_stats_" + SLUG;
      function getStats() {{
        try {{
          return JSON.parse(localStorage.getItem(KEY)) || {{ views: 0, likes: 0, liked: false, comments: [] }};
        }} catch(e) {{ return {{ views: 0, likes: 0, liked: false, comments: [] }}; }}
      }}
      function saveStats(st) {{ localStorage.setItem(KEY, JSON.stringify(st)); }}
      function renderStats() {{
        const st = getStats();
        document.getElementById("viewCount").textContent = st.views;
        document.getElementById("likeCount").textContent = st.likes;
        const btn = document.getElementById("likeBtn");
        btn.classList.toggle("liked", !!st.liked);
        const list = document.getElementById("commentList");
        list.innerHTML = (st.comments || []).map(c =>
          `<div class="comment-item"><strong>${{c.name}}</strong> <span class="meta">(${{c.time}})</span><br>${{c.text}}</div>`
        ).join("");
      }}
      function toggleLike() {{
        const st = getStats();
        st.liked = !st.liked;
        st.likes = Math.max(0, (st.likes || 0) + (st.liked ? 1 : -1));
        saveStats(st);
        renderStats();
      }}
      function addComment() {{
        const bodyEl = document.getElementById("cBody");
        const text = bodyEl.value.trim();
        if (!text) return;
        const name = document.getElementById("cName").value.trim() || "通りすがりの読者";
        const esc = s => s.replace(/[&<>"']/g, m => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[m]));
        const st = getStats();
        st.comments.unshift({{ name: esc(name), text: esc(text), time: new Date().toLocaleDateString("ja-JP") }});
        bodyEl.value = "";
        saveStats(st);
        renderStats();
      }}
      (function init() {{
        const st = getStats();
        st.views = (st.views || 0) + 1;
        saveStats(st);
        renderStats();
      }})();
    </script>
    """

    inner = f"""
    <article class="article-paper">
      <div class="card-top">
        <span class="tag">{category}</span>
        <span class="tag-sub">🛍️ おすすめ{len(products_cards)}選</span>
        <span class="meta">公開日: {date_str}</span>
      </div>
      <h1>{html.escape(art['title'])}</h1>
      {takeaways_html}
      {content_html}
      {products_html}
      {engage_html}
    </article>
    """
    return render_html_page(art["title"], inner)


def build_admin_page(
    articles: list[dict],
    latest_trends: dict[str, list[dict]],
    config: dict,
    otp_password: str,
) -> None:
    admin_data = {
        "updated_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST"),
        "total_articles": len(articles),
        "config": config,
        "latest_trends": latest_trends,
        "articles": list(reversed(articles)),
    }
    encrypted = encrypt_text(json.dumps(admin_data, ensure_ascii=False), otp_password)

    admin_html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="robots" content="noindex, nofollow">
  <title>管理者ダッシュボード | {html.escape(SITE_TITLE)}</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #2b1e16;
      color: #fdf8f2;
      margin: 0;
      padding: 24px 16px;
      line-height: 1.65;
    }}
    .wrap {{ max-width: 960px; margin: 0 auto; }}
    .auth-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 20px;
      margin: 36px auto;
    }}
    .login-card {{
      background: #3c2a21;
      border: 1px solid #5c4336;
      border-radius: 16px;
      padding: 26px;
    }}
    input, textarea, select {{
      width: 100%;
      padding: 11px 12px;
      border-radius: 8px;
      border: 1px solid #6b4e3d;
      background: #241811;
      color: #fff;
      font-size: 0.95rem;
      margin-top: 6px;
      margin-bottom: 14px;
      box-sizing: border-box;
      font-family: inherit;
    }}
    button {{
      padding: 11px 18px;
      background: #d97742;
      color: #fff;
      border: none;
      border-radius: 8px;
      font-size: 0.95rem;
      font-weight: bold;
      cursor: pointer;
    }}
    button.run-btn {{ background: #15803d; }}
    .err {{ color: #fca5a5; font-size: 0.88rem; margin-top: 10px; display: none; }}
    .ok-msg {{ color: #86efac; font-size: 0.88rem; margin-top: 10px; display: none; }}
    #dashboard {{ display: none; }}
    .top-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      border-bottom: 1px solid #5c4336;
      padding-bottom: 16px;
      margin-bottom: 24px;
    }}
    .panel {{
      background: #3c2a21;
      border: 1px solid #5c4336;
      border-radius: 14px;
      padding: 20px;
      margin-bottom: 20px;
    }}
    .badge {{
      display: inline-block;
      background: #d97742;
      color: #fff;
      font-size: 0.75rem;
      padding: 2px 10px;
      border-radius: 999px;
      font-weight: bold;
    }}
    .trend-box {{
      background: #241811;
      border-left: 3px solid #f59e0b;
      padding: 12px 14px;
      margin: 12px 0;
      border-radius: 6px;
      font-size: 0.92rem;
    }}
    .src-list {{ margin: 8px 0 0; padding-left: 18px; }}
    .src-list li {{ margin-bottom: 6px; font-size: 0.9rem; }}
    a {{ color: #fdba74; text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .trend-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
      gap: 14px;
      margin-top: 12px;
    }}
    .trend-col {{
      background: #241811;
      border: 1px solid #5c4336;
      border-radius: 10px;
      padding: 14px;
    }}
    .trend-col h4 {{ margin: 0 0 8px; color: #fcd34d; font-size: 0.92rem; }}
    .trend-col ul {{ margin: 0; padding-left: 16px; font-size: 0.85rem; }}
    .status-msg {{
      margin-top: 12px;
      padding: 10px 14px;
      border-radius: 8px;
      background: #241811;
      font-size: 0.9rem;
      display: none;
    }}
    label {{ font-size: 0.88rem; font-weight: bold; color: #fde68a; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <h2 style="margin:0;">☕ {html.escape(SITE_TITLE)} 管理室</h2>
      <a href="./index.html">← 公開サイトへ戻る</a>
    </div>

    <div id="loginBox" class="auth-grid">
      <div class="login-card">
        <span class="badge">STEP 1</span>
        <h3 style="margin:10px 0 6px;">📩 使い捨てパスワードを発行</h3>
        <p style="color:#d6c5b3;font-size:0.86rem;">
          固定の「発行用マスターパスワード」を入力すると、新しい16桁パスワードを生成して管理者メールへ送信します。
        </p>
        <label>🔑 GitHub Fine-grained Token（ブラウザ保存用）</label>
        <input type="password" id="loginGhToken" placeholder="github_pat_...">
        <label>🛡️ 発行用マスターパスワード（固定）</label>
        <input type="password" id="masterPwInput" placeholder="MASTER_PASSWORD">
        <button style="width:100%;" onclick="requestOtpEmail()">📩 新しいパスワードを発行してメール送信</button>
        <div id="otpSendOk" class="ok-msg"></div>
        <div id="otpSendErr" class="err"></div>
      </div>

      <div class="login-card">
        <span class="badge">STEP 2</span>
        <h3 style="margin:10px 0 6px;">🔓 メールに届いたパスワードで入室</h3>
        <p style="color:#d6c5b3;font-size:0.86rem;">
          管理者メールに届いた16桁のワンタイムパスワードを入力してダッシュボードを復号します。
        </p>
        <label>✉️ ワンタイムパスワード（16桁）</label>
        <input type="password" id="pwInput" placeholder="メールに届いた16桁を入力">
        <button class="run-btn" style="width:100%;" onclick="unlock()">🔓 ダッシュボードへログイン</button>
        <div id="errMsg" class="err">パスワードが違います（再発行した場合は1〜2分後に画面を更新してください）</div>
      </div>
    </div>

    <div id="dashboard">
      <div class="top-bar">
        <div>
          <h1 style="margin:0;font-size:1.4rem;">☕ 編集長オーダー＆トレンド分析室</h1>
          <div id="metaInfo" style="color:#d6c5b3;font-size:0.85rem;margin-top:4px;"></div>
        </div>
        <a href="./index.html">← 公開サイトへ</a>
      </div>

      <div class="panel">
        <h2 style="margin-top:0;font-size:1.12rem;">🎛️ AIへの記事リクエスト・更新頻度の直接変更</h2>
        <label>🔑 GitHub Fine-grained Token（ブラウザ保存用）</label>
        <input type="password" id="ghToken" placeholder="github_pat_...">

        <label>⏰ 自動更新の頻度</label>
        <select id="cfgFreq">
          <option value="3_per_day">1日3回（朝 8:00 / 昼 12:30 / 夜 20:00）</option>
          <option value="2_per_day">1日2回（朝 8:00 / 夜 20:00）</option>
          <option value="1_per_day">1日1回（朝 8:00 のみ）</option>
          <option value="paused">自動更新を一時停止（手動のみ）</option>
        </select>
    
<div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
  <button type="button" onclick="setPresetMode('normal')" style="padding:6px 12px;border-radius:8px;border:1px solid #cbd5e1;background:#f8fafc;color:#1e293b;font-size:12px;font-weight:bold;cursor:pointer;">✨ 通常テック・ガジェット</button>
  <button type="button" onclick="setPresetMode('stock')" style="padding:6px 12px;border-radius:8px;border:1px solid #0f766e;background:#f0fdfa;color:#0f766e;font-size:12px;font-weight:bold;cursor:pointer;">📈 経済・注目企業（ESG分析）</button>
  <button type="button" onclick="setPresetMode('news')" style="padding:6px 12px;border-radius:8px;border:1px solid #2563eb;background:#eff6ff;color:#2563eb;font-size:12px;font-weight:bold;cursor:pointer;">📰 ニュース解説のみ（商品なし）</button>
</div>
        <label>✍️ 書いてほしい記事のテーマ・方向性リクエスト</label>
        <textarea id="cfgTopic" rows="3"></textarea>

        <label>🛍️ 1記事あたりの紹介商品数</label>
        <select id="cfgProdCount">
          <option value="10">10個（徹底比較・おすすめ10選）</option>
          <option value="5">5個（厳選ベスト5）</option>
          <option value="3">3個（コンパクト3選）</option>
          <option value="1">1個（一点集中ピックアップ）</option>
            <option value="0">0個（商品を紹介しない・ニュース解説のみ）</option>
  <option value="-1">AIにおまかせ（記事内容から自動判定）</option>
        </select>

        <label>📌 おすすめ商品の書き方・選定ポリシー</label>
        <textarea id="cfgProdPolicy" rows="2"></textarea>

        <div style="display:flex;gap:10px;flex-wrap:wrap;">
          <button onclick="saveRemoteConfig(false)">💾 リクエストを保存する</button>
          <button class="run-btn" onclick="saveRemoteConfig(true)">⚡ 保存して今すぐ1本記事を生成</button>
        </div>
        <div id="apiStatus" class="status-msg"></div>
      </div>

      <div class="panel">
        <h2 style="margin-top:0;font-size:1.1rem;">🌐 最新実行時に取得した世の中のトレンド・ニュース材料</h2>
        <div id="trendContainer" class="trend-grid"></div>
      </div>

      <h2 style="font-size:1.15rem;">📝 公開記事ごとの参考元・AI選定理由ログ</h2>
      <div id="articlesContainer"></div>
    </div>
  </div>

  <script>
    const ENC = {json.dumps(encrypted)};
    const OWNER = "{REPO_OWNER}";
    const REPO = "{REPO_NAME}";

    document.getElementById("loginGhToken").value = localStorage.getItem("gh_admin_pat") || "";
        function setPresetMode(mode) {{
          const topicEl = document.getElementById('cfgTopic');
          const countEl = document.getElementById('cfgProdCount');
          const policyEl = document.getElementById('cfgProdPolicy');

          if (mode === 'normal') {{
            topicEl.value = '最新AIツールやガジェットを分かりやすく解説してください。';
            countEl.value = '3';
            policyEl.value = 'メリットと注意点を分かりやすく整理してください。実物商品と無形サービスを正しく区別して紹介してください。';
          }} else if (mode === 'stock') {{
            topicEl.value = '現在の経済状況・市場の注目度・企業の社会貢献度（ESG・サステナビリティ）を踏まえて、今注目すべき企業や銘柄の動向を分かりやすく解説してください。';
            countEl.value = '3';
            policyEl.value = '経済環境との相性、市場での注目理由、社会貢献への取り組みを3つの軸で整理してください。具体的な株価の数値は記載せず、事業の特徴を中心に紹介してください。';
          }} else if (mode === 'news') {{
            topicEl.value = '最新のIT・経済・社会トレンドニュースの背景とポイントを分かりやすく解説してください。';
            countEl.value = '0';
            policyEl.value = '今回は商品や企業の紹介は行わず、ニュースの要点と今後の見通しだけを純粋な解説記事としてまとめてください。';
          }}
        }}
    function b64ToBytes(b64) {{
      const bin = atob(b64);
      const arr = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
      return arr;
    }}
    function utf8ToB64(str) {{
      const bytes = new TextEncoder().encode(str);
      let bin = "";
      for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      return btoa(bin);
    }}
    function esc(str) {{
      return String(str || "").replace(/[&<>"']/g, s => ({{
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
      }}[s]));
    }}

    async function requestOtpEmail() {{
      const okEl = document.getElementById("otpSendOk");
      const errEl = document.getElementById("otpSendErr");
      okEl.style.display = "none";
      errEl.style.display = "none";

      const token = document.getElementById("loginGhToken").value.trim();
      const masterPw = document.getElementById("masterPwInput").value.trim();
      if (!token || !masterPw) {{
        errEl.textContent = "GitHubトークンとマスターパスワードの両方を入力してください。";
        errEl.style.display = "block";
        return;
      }}
      localStorage.setItem("gh_admin_pat", token);

      try {{
        const dispUrl = `https://api.github.com/repos/${{OWNER}}/${{REPO}}/actions/workflows/issue-otp.yml/dispatches`;
        const res = await fetch(dispUrl, {{
          method: "POST",
          headers: {{
            "Authorization": `Bearer ${{token}}`,
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json"
          }},
          body: JSON.stringify({{ ref: "main", inputs: {{ master_password: masterPw }} }})
        }});
        if (!res.ok) throw new Error(await res.text());
        okEl.textContent = "✅ パスワード発行リクエストを送信しました！約1分後にGmailへ16桁のパスワードが届いたら、このページを再読み込み（↻）して右側からログインしてください。";
        okEl.style.display = "block";
      }} catch (e) {{
        errEl.textContent = "❌ 送信エラー: " + e.message;
        errEl.style.display = "block";
      }}
    }}

    async function unlock() {{
      const pw = document.getElementById("pwInput").value.trim();
      const errEl = document.getElementById("errMsg");
      errEl.style.display = "none";
      try {{
        const keyMaterial = await crypto.subtle.importKey(
          "raw", new TextEncoder().encode(pw), "PBKDF2", false, ["deriveKey"]
        );
        const key = await crypto.subtle.deriveKey(
          {{ name: "PBKDF2", salt: b64ToBytes(ENC.salt), iterations: 120000, hash: "SHA-256" }},
          keyMaterial,
          {{ name: "AES-GCM", length: 256 }},
          false,
          ["decrypt"]
        );
        const decrypted = await crypto.subtle.decrypt(
          {{ name: "AES-GCM", iv: b64ToBytes(ENC.iv) }},
          key,
          b64ToBytes(ENC.ct)
        );
        const data = JSON.parse(new TextDecoder().decode(decrypted));
        renderDashboard(data);
        document.getElementById("loginBox").style.display = "none";
        document.getElementById("dashboard").style.display = "block";
      }} catch (e) {{
        errEl.style.display = "block";
      }}
    }}

    document.getElementById("pwInput").addEventListener("keydown", e => {{
      if (e.key === "Enter") unlock();
    }});

    function renderDashboard(data) {{
      document.getElementById("metaInfo").textContent =
        `最終更新: ${{data.updated_at}} / 総記事数: ${{data.total_articles}}本`;

      document.getElementById("ghToken").value = localStorage.getItem("gh_admin_pat") || "";
      const cfg = data.config || {{}};
      if (cfg.frequency) document.getElementById("cfgFreq").value = cfg.frequency;
      if (cfg.topic_request) document.getElementById("cfgTopic").value = cfg.topic_request;
      if (cfg.product_count) document.getElementById("cfgProdCount").value = String(cfg.product_count);
      if (cfg.product_policy) document.getElementById("cfgProdPolicy").value = cfg.product_policy;

      const trendEl = document.getElementById("trendContainer");
      trendEl.innerHTML = "";
      for (const [srcName, items] of Object.entries(data.latest_trends || {{}})) {{
        const lis = (items || []).map(it =>
          `<li><a href="${{esc(it.url)}}" target="_blank" rel="noopener">${{esc(it.title)}}</a></li>`
        ).join("");
        trendEl.innerHTML += `<div class="trend-col"><h4>${{esc(srcName)}}</h4><ul>${{lis || "<li>取得なし</li>"}}</ul></div>`;
      }}

      const artEl = document.getElementById("articlesContainer");
      artEl.innerHTML = "";
      for (const art of (data.articles || [])) {{
        const refs = (art.referenced_sources || []).map(r =>
          `<li><strong>[${{esc(r.source_name)}}]</strong> <a href="${{esc(r.url)}}" target="_blank" rel="noopener">${{esc(r.title)}}</a></li>`
        ).join("");
        artEl.innerHTML += `
          <div class="panel">
            <div><span class="badge">${{esc(art.category || "記事")}}</span> <span style="color:#d6c5b3;font-size:0.85rem;margin-left:8px;">${{esc(art.date)}}</span></div>
            <h3 style="margin:10px 0 8px;"><a href="./${{esc(art.slug)}}.html" target="_blank">${{esc(art.title)}}</a></h3>
            <div class="trend-box"><strong>💡 世の中の関心・選定理由：</strong><br>${{esc(art.trend_analysis || "記録なし")}}</div>
            <div style="font-size:0.9rem;color:#fde68a;margin-top:10px;"><strong>🔗 参考にした元情報・トレンド：</strong></div>
            <ul class="src-list">${{refs || "<li style='color:#9c8878;'>記録なし</li>"}}</ul>
          </div>
        `;
      }}
    }}

    function buildWorkflowYaml(freq) {{
      let sched = "";
      if (freq === "3_per_day") {{
        sched = "  schedule:\\n    - cron: '0 23 * * *'\\n    - cron: '30 3 * * *'\\n    - cron: '0 11 * * *'\\n";
      }} else if (freq === "2_per_day") {{
        sched = "  schedule:\\n    - cron: '0 23 * * *'\\n    - cron: '0 11 * * *'\\n";
      }} else if (freq === "1_per_day") {{
        sched = "  schedule:\\n    - cron: '0 23 * * *'\\n";
      }}
      return `name: Auto Generate & Publish Media

on:
${{sched}}  workflow_dispatch:

permissions:
  contents: write

jobs:
  build-and-publish:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.12'

      - name: Install dependencies
        run: pip install -r requirements.txt

      - name: Generate article and build HTML
        env:
          GEMINI_API_KEY: \\${{{{ secrets.GEMINI_API_KEY }}}}
          MASTER_PASSWORD: \\${{{{ secrets.MASTER_PASSWORD }}}}
          GMAIL_USER: \\${{{{ secrets.GMAIL_USER }}}}
          GMAIL_APP_PASSWORD: \\${{{{ secrets.GMAIL_APP_PASSWORD }}}}
          ADMIN_EMAIL: \\${{{{ secrets.ADMIN_EMAIL }}}}
        run: python agent.py

      - name: Commit and push site files
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add memory.json config.json admin_state.enc content/ docs/
          git diff --staged --quiet || git commit -m "feat: publish new AI generated article"
          git push
`;
    }}

    async function upsertGitHubFile(token, path, contentStr, message) {{
      const url = `https://api.github.com/repos/${{OWNER}}/${{REPO}}/contents/${{path}}`;
      const headers = {{
        "Authorization": `Bearer ${{token}}`,
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json"
      }};
      let sha = undefined;
      const getRes = await fetch(url, {{ headers }});
      if (getRes.ok) {{
        const existing = await getRes.json();
        sha = existing.sha;
      }}
      const body = {{ message, content: utf8ToB64(contentStr) }};
      if (sha) body.sha = sha;
      const putRes = await fetch(url, {{ method: "PUT", headers, body: JSON.stringify(body) }});
      if (!putRes.ok) {{
        const err = await putRes.text();
        throw new Error(`${{path}} の更新失敗: ${{err}}`);
      }}
    }}

    async function saveRemoteConfig(triggerNow) {{
      const statusEl = document.getElementById("apiStatus");
      statusEl.style.display = "block";
      const token = document.getElementById("ghToken").value.trim();
      if (!token) {{
        statusEl.textContent = "⚠️ 先にGitHub Fine-grained Tokenを入力してください。";
        return;
      }}
      localStorage.setItem("gh_admin_pat", token);

      const newConfig = {{
        frequency: document.getElementById("cfgFreq").value,
        topic_request: document.getElementById("cfgTopic").value.trim(),
        product_count: parseInt(document.getElementById("cfgProdCount").value, 10),
        product_policy: document.getElementById("cfgProdPolicy").value.trim()
      }};

      try {{
        statusEl.textContent = "⏳ GitHubの設定ファイルとスケジュールを更新中...";
        await upsertGitHubFile(
          token,
          "config.json",
          JSON.stringify(newConfig, null, 2),
          "chore: update editorial config from admin dashboard"
        );
        await upsertGitHubFile(
          token,
          ".github/workflows/deploy.yml",
          buildWorkflowYaml(newConfig.frequency),
          "chore: update schedule frequency from admin dashboard"
        );

        if (triggerNow) {{
          statusEl.textContent = "⏳ 新しい指示でAI記事の生成を開始しています...";
          const dispUrl = `https://api.github.com/repos/${{OWNER}}/${{REPO}}/actions/workflows/deploy.yml/dispatches`;
          const dispRes = await fetch(dispUrl, {{
            method: "POST",
            headers: {{
              "Authorization": `Bearer ${{token}}`,
              "Accept": "application/vnd.github+json",
              "Content-Type": "application/json"
            }},
            body: JSON.stringify({{ ref: "main" }})
          }});
          if (!dispRes.ok) throw new Error("ワークフロー起動失敗: " + await dispRes.text());
          statusEl.textContent = "✅ 設定を保存し、今すぐ記事生成をスタートしました！約1〜2分後に公開サイトへ反映されます。";
        }} else {{
          statusEl.textContent = "✅ 設定と更新頻度をGitHubへ保存しました！次回の自動実行から反映されます。";
        }}
      }} catch (e) {{
        statusEl.textContent = "❌ エラー: " + e.message;
      }}
    }}
  </script>
</body>
</html>"""

    with open("docs/admin.html", "w", encoding="utf-8") as f:
        f.write(admin_html)


def build_site(
    articles: list[dict],
    latest_trends: dict[str, list[dict]],
    config: dict,
    otp_password: str,
) -> None:
    os.makedirs("docs", exist_ok=True)
    with open("docs/.nojekyll", "w", encoding="utf-8") as f:
        f.write("")

    cards_html = []
    for art in reversed(articles):
        with open(f"docs/{art['slug']}.html", "w", encoding="utf-8") as f:
            f.write(render_article_html(art))

        category = html.escape(art.get("category", "最新テック"))
        safe_slug = html.escape(art["slug"])
        prod_len = len(art.get("products", []))
        prod_badge = f'<span class="tag-sub">🛍️ {prod_len}選</span>' if prod_len else ""
        cards_html.append(f"""
        <article class="card" data-slug="{safe_slug}">
          <div>
            <div class="card-top">
              <span class="tag">{category}</span>
              {prod_badge}
              <span class="meta">{html.escape(art['date'])}</span>
            </div>
            <h2><a href="./{safe_slug}.html">{html.escape(art['title'])}</a></h2>
            <p>{html.escape(art['summary'])}</p>
          </div>
          <div class="card-footer">
            <span class="card-stats">👁️ 0 · ❤️ 0</span>
            <a class="read-more" href="./{safe_slug}.html">記事を読む →</a>
          </div>
        </article>
        """)

    index_script = """
    <script>
      document.querySelectorAll(".card[data-slug]").forEach(card => {
        const slug = card.getAttribute("data-slug");
        try {
          const st = JSON.parse(localStorage.getItem("media_stats_" + slug));
          if (st) {
            const el = card.querySelector(".card-stats");
            if (el) el.textContent = `👁️ ${st.views || 0} · ❤️ ${st.likes || 0}`;
          }
        } catch(e) {}
      });
    </script>
    """
    index_body = '<h2 class="section-heading">☕ 最新記事一覧</h2><div class="grid">' + "".join(cards_html) + "</div>" + index_script
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(render_html_page("ホーム", index_body, is_index=True))

    build_admin_page(articles, latest_trends, config, otp_password)


def issue_otp_only():
    master_pw = os.environ.get("MASTER_PASSWORD", "").strip()
    input_pw = os.environ.get("INPUT_MASTER_PASSWORD", "").strip()
    if not master_pw or input_pw != master_pw:
        raise PermissionError("Master password verification failed.")

    new_otp = get_or_rotate_otp(force_new=True)
    memory = load_json("memory.json", {"articles": []})
    config = load_json("config.json", {
        "frequency": "3_per_day",
        "topic_request": "最新AIツールやガジェットを分かりやすく解説してください。",
        "product_count": 10,
        "product_policy": "メリットと注意点を分かりやすく整理してください。",
    })
    build_admin_page(memory["articles"], {}, config, new_otp)
    print("Successfully issued new OTP and updated admin.html")


def main():
    if "--issue-otp" in sys.argv:
        issue_otp_only()
        return

    otp = get_or_rotate_otp(force_new=False)
    memory = load_json("memory.json", {"articles": []})
    config = load_json("config.json", {
        "frequency": "3_per_day",
        "topic_request": "最新AIツールやガジェットを分かりやすく解説してください。",
        "product_count": 10,
        "product_policy": "メリットと注意点を分かりやすく整理してください。",
    })
    past_titles = [a["title"] for a in memory["articles"]]
    collected_data = fetch_all_trends_and_news()

    article = generate_article(collected_data, past_titles, config)
    now = datetime.now(JST)
    date_str = now.strftime("%Y-%m-%d %H:%M")
    slug = sanitize_slug(article.slug, now.strftime("post-%Y%m%d%H%M"))

    existing_slugs = {a["slug"] for a in memory["articles"]}
    if slug in existing_slugs:
        slug = f"{slug}-{now.strftime('%H%M')}"

    os.makedirs("content", exist_ok=True)
    md_path = f"content/{slug}.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# {article.title}\n\n{article.body_markdown}\n")

    memory["articles"].append({
        "date": date_str,
        "slug": slug,
        "category": article.category,
        "title": article.title,
        "summary": article.summary,
        "takeaways": article.takeaways,
        "products": [p.model_dump() for p in article.products],
        "trend_analysis": article.trend_analysis,
        "referenced_sources": [s.model_dump() for s in article.referenced_sources],
    })
    save_json(memory, "memory.json")
    build_site(memory["articles"], collected_data, config, otp)
    print(f"Published: {article.title} -> docs/{slug}.html")


if __name__ == "__main__":
    main()
