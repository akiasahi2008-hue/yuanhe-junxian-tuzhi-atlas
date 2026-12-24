# 『元和郡県図志』歴史地理情報システム（唐宋比較GIS）

唐・元和八年（813年）に宰相・李吉甫が撰進した全国地理総志**『元和郡県図志』**（全四十巻・現存三十四巻）を、固有表現抽出（NER）と歴史GISの手法で構造化し、北宋初期の全国地理総志**『太平寰宇記』**のデータと重ね合わせて、唐宋の政区・戸口・距離の変遷を読み解くインタラクティブ歴史地図システムです。

- **公開サイト**: https://www.aki-asahi.com/hobby/史書/元和郡県図志/index.html
- **姉妹プロジェクト（北宋『太平寰宇記』GIS）**: https://github.com/akiasahi2008-hue/taiping-huanyuji-atlas

---

## 🌟 プロジェクトの概要と特徴

1. **『元和郡県図志』現存三十四巻の構造化**
   - **唐十道**（關內・河南・河東・河北・山南・淮南・江南・劍南・嶺南・隴右）
   - **43鎮**（京畿・都畿・節度使・觀察使・經略使・都防禦使・都護府など）
   - **257州府**（州境・八到・開元戸・元和戸・郷数・貢賦・管県・州治座標）
   - **1,288県**（等級・州治からの方位と里程・建置沿革・州治座標）
   - **2,757箇所の山川古跡**（水系・山岳・故城・古跡・陵墓・祠廟・関津の7分類）
   - **1,618本の八到里程エッジ**（うち1,499本を座標解決）

2. **唐宋比較レイヤー（『太平寰宇記』突合）**
   - 唐の十道・節度使／觀察使体制と、北宋初の十三道・389州府体制を重ね合わせて表示。
   - 唐側257州府のうち**229州府**を宋側州府と突合し、境界・道所属・戸口・里程の変化を比較（未突合28州府も保持）。
   - 宋側の四至八到**1,670本**の里程ネットワークも重畳可能。

3. **戸口・距離の比較**
   - 唐：開元戸 **5,959,776** ／ 元和戸 **2,121,104**
   - 宋（突合229州府）：皇朝戸 **5,004,590**（主戸 2,842,971 ／ 客戸 1,900,095）
   - 唐の開元戸（突合229州府分）**6,434,461** との比較、宋全州府戸数 **6,238,958** も収録。
   - 距離換算の目安：唐里 ≈ 0.45 km、宋里 ≈ 0.372 km。

4. **5つの表示モード（宋風クラシカル・朱色テーマのWebGIS）**
   - **輿図政区**：唐十道・43鎮・州府・県の標準歴史輿図
   - **唐宋比較**：唐（元和）十道・節度使と宋（太平寰宇記）十三道・州府の重畳比較
   - **唐宋戸口**：開元戸・元和戸・宋皇朝戸のバブル比較
   - **八到里程網**：唐・宋の里程ネットワークと唐宋の距離変化
   - **山川古跡**：2,757箇所の山川古跡をカテゴリ別に表示
   - 拡大に応じて1,288県・2,757山川古跡が自動表示され、州府・県・古跡・節度使・宋州府の詳細カードを閲覧可能。

5. **沿革・山川古跡解説の現代語訳と漢文原文の併載**
   - 州府沿革189件・県建置沿革1,259件（計1,448件、約22万字）に加え、山川古跡2,757件の解説文についても、AI翻訳による現代日本語訳を収録。年号には西暦を括弧で併記（例：開皇三年（583年））。
   - 詳細カードの「州府沿革」「県建置沿革」および山川古跡の解説は現代語訳を既定表示し、末尾の「▶ 漢文原文を表示」を開くと底本の漢文原文を参照可能。
   - 県詳細の山川古跡一覧・検索結果のプレビューも現代語訳を表示します。

---

## 📂 ディレクトリ構成

```text
.
├── index.html                     # メインWebGISアプリケーション
├── css/
│   └── style.css                  # スタイルシート（宋風クラシカルデザイン）
├── js/
│   ├── app.js                     # 描画・投影・検索・比較モードのロジック
│   ├── yuanhe_atlas_data.js       # 構造化データバンドル（唐＋宋比較データ）
│   ├── china_geo_data.js          # 現代省境・河川水系データ
│   └── search_norm.js             # 検索用の漢字正規化（異体字・繁体字対応）
├── assets/
│   ├── terrain_relief.webp        # 地形陰影レリーフ
│   └── favicon.svg
├── data/                          # 構造化JSON・CSV・唐宋比較データ
│   ├── yuanhe_states.json / yuanhe_prefectures.json / .csv
│   ├── yuanhe_counties.json / yuanhe_counties_enriched.json / .csv
│   ├── yuanhe_landmarks.json / yuanhe_landmarks_enriched.json / .csv
│   ├── yuanhe_edges.json / yuanhe_distance_network.csv
│   ├── yuanhe_daos.json / yuanhe_zhen.json
│   ├── yuanhe_intro_ja.json       # 沿革（州府189・県1,259）の現代語訳＋西暦注記
│   ├── yuanhe_landmarks_ja.json   # 山川古跡2,757件の解説現代語訳＋西暦注記
│   └── yuanhe_song_compare.json  # 宋側突合・比較データ
├── geojson/                       # 標準RFC 7946 GeoJSON（8ファイル）
│   ├── dao_regions.geojson        # 唐十道
│   ├── zhen_regions.geojson       # 節度使・觀察使43鎮
│   ├── prefectures.geojson        # 唐257州府
│   ├── counties.geojson           # 唐1,288県
│   ├── landmarks.geojson          # 山川古跡2,757
│   ├── distance_network.geojson   # 唐八到里程1,618
│   ├── song_daos.geojson          # 宋初十三道
│   └── song_prefectures.geojson   # 宋389州府
├── scripts/                       # 取得・解析・ビルド・デプロイ用スクリプト
│   ├── 01_fetch_texts.py          # Wikisourceから原文wikitext取得
│   ├── 02_parse_and_ner.py        # 州・県・山川古跡・八到・戸口の抽出
│   ├── 03_build_atlas_data.py     # 宋突合・座標付与・GeoJSON/JSバンドル生成
│   ├── 04_annotate_intro_era.py   # 沿革現代語訳に元号の西暦を括弧追記
│   └── ftp_upload_yuanhe.py       # FTPアップロード用
├── 原文/                          # Wikisource『元和郡縣圖志』現存34巻＋目録（wikitext）
└── source.txt
```

---

## 🚀 ローカルでの実行方法

Webブラウザで直接 `index.html` を開くか、ローカルHTTPサーバーを起動してアクセスします。

```bash
python -m http.server 8000
# ブラウザで http://localhost:8000/ を開く
```

---

## 🛠 データ構築パイプライン

```bash
python scripts/01_fetch_texts.py      # 原文/ に wikitext を取得（取得済みならスキップ）
python scripts/02_parse_and_ner.py    # data/yuanhe_*.json を生成
python scripts/04_annotate_intro_era.py # 任意：沿革現代語訳に西暦を追記（data/yuanhe_intro_ja.json）
python scripts/03_build_atlas_data.py # 現代語訳の読込・宋突合・座標・GeoJSON・JSバンドルを生成
```

- `data/yuanhe_intro_ja.json` は『元和郡県図志』の沿革原文（州府189件・県1,259件）を現代日本語に翻訳したもので、`intro_ja` として `data/yuanhe_prefectures.json`・`data/yuanhe_counties_enriched.json`・`js/yuanhe_atlas_data.js` に取り込まれます。ファイルが無い場合は原文のみ表示になります。
- `data/yuanhe_landmarks_ja.json` は山川古跡2,757件の解説原文を現代日本語に翻訳したもので、`desc_ja` として `data/yuanhe_landmarks.csv`・`data/yuanhe_landmarks_enriched.json`・`geojson/landmarks.geojson`・`js/yuanhe_atlas_data.js` に取り込まれます。ファイルが無い場合は原文のみ表示になります。

- `02_parse_and_ner.py` は、州境・八到・開元戸／元和戸・郷数・貢賦・管県・県の等級／方位／里程・山川古跡を正規表現とルールベースで抽出します。
- `03_build_atlas_data.py` は、兄弟プロジェクト『太平寰宇記』GIS の `js/taiping_atlas_data.js` と `data/reference_geo.json` を読み込み、宋側州府との突合（229/257州府）、唐宋の道対応、戸口・距離、州府ポリゴン・県座標・古跡座標を生成します。太平寰宇記データの場所は環境変数 `TAIPING_BASE` で変更できます（既定：`../太平寰宇記`）。
- 底本は四庫全書本系統のWikisourceテキストで、欠巻（巻19・20・23・24・35・36）および半欠（巻18）・頁欠（巻25）はそのまま欠落として扱います（例：淮南道は欠巻のため州府0。巻26浙東觀察使は現存）。底本の明らかな異体字（礠州→磁州、滬州→瀘州、滬川→瀘川、鬆州→松州など）は通行字に正規化し、潞州開元戸「六元四千二百七十六」は「六萬四千二百七十六（64,276）」に校正しています（`原文/` のwikitext自体は不改変）。一方、意味の取れない伝写崩れ（例「棗至州」「燕南至州」）は推測補正せず原文のまま保持しています。巻38「附貢州」節は安南都護府管内の朝貢七小州（長州・郡州・諒州・武安州・唐林州・武定州・貢州）の集合見出しのため「附貢七州」として収録しています。

---

## 📜 データソース・ライセンス

- **底本テキスト**：唐・李吉甫撰『元和郡県図志』（Wikisource『元和郡縣圖志』四庫全書本）https://zh.wikisource.org/wiki/元和郡縣圖志
- **比較データ**：北宋・楽史撰『太平寰宇記』（本プロジェクト姉妹サイトの構造化データ）
- **地図ベース**：現代中国省境・河川データおよび地形陰影（姉妹プロジェクトから再利用）
- **データ形式**：JSON / CSV / GeoJSON はオープンデータとして公開しています。歴史学・地理学・デジタル人文学（DH）の研究・教育にご活用ください。
