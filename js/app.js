/**
 * 『元和郡県図志』唐・元和八年天下輿図 インタラクティブ歴史GISコントローラ
 * 唐十道・節度使／觀察使・州府・県・八到里程・山川古跡と、
 * 北宋『太平寰宇記』の宋初十三道・州府・皇朝戸口・四至八到を重ねて比較する。
 */
(function () {
  'use strict';

  const RAD_TO_DEG = 180 / Math.PI;
  const DEG_TO_RAD = Math.PI / 180;
  const TANG_LI_KM = 0.45;
  let SONG_LI_KM = 0.3559;

  function escHtml(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function fmtNum(n) {
    if (n == null || isNaN(n)) return '記載なし';
    return Number(n).toLocaleString('ja-JP');
  }

  function fmtOrDash(n) {
    if (n == null || isNaN(n) || n === 0) return '—';
    return Number(n).toLocaleString('ja-JP');
  }

  function fmtHouseholds(n) {
    if (n == null || isNaN(n)) return '記載なし';
    return `${Number(n).toLocaleString('ja-JP')} 戸`;
  }

  function pctChange(newVal, oldVal) {
    if (newVal == null || oldVal == null || !oldVal) return null;
    return ((newVal - oldVal) / oldVal) * 100;
  }

  function fmtPct(p, digits = 1) {
    if (p == null || isNaN(p)) return '—';
    const sign = p > 0 ? '+' : '';
    return sign + p.toFixed(digits) + '%';
  }

  function normalizeSearchText(str) {
    const api = window.TaipingSearchNorm;
    if (api && typeof api.normalize === 'function') return api.normalize(str);
    const s = String(str == null ? '' : str);
    const base = typeof s.normalize === 'function' ? s.normalize('NFKC') : s;
    return base.toLowerCase();
  }

  class MercatorProjector {
    constructor(width, height, bounds) {
      this.width = width;
      this.height = height;
      this.bounds = bounds;
      const spanLng = bounds.east - bounds.west;
      const spanLat = (this._latToMerc(bounds.north) - this._latToMerc(bounds.south)) * RAD_TO_DEG;
      this.scale = Math.min(width / spanLng, height / spanLat);
      this.padX = (width - spanLng * this.scale) * 0.5;
      this.padY = (height - spanLat * this.scale) * 0.5;
      this.northMerc = this._latToMerc(bounds.north);
    }

    _latToMerc(lat) {
      const clamped = Math.max(-80, Math.min(80, lat));
      return Math.log(Math.tan(Math.PI * 0.25 + clamped * DEG_TO_RAD * 0.5));
    }

    toScreen(lng, lat) {
      const x = (lng - this.bounds.west) * this.scale + this.padX;
      const y = (this.northMerc - this._latToMerc(lat)) * RAD_TO_DEG * this.scale + this.padY;
      return [x, y];
    }

    ringToSvgPath(ring) {
      if (!ring || !ring.length) return '';
      let out = '';
      for (let i = 0; i < ring.length; i++) {
        const [px, py] = this.toScreen(ring[i][0], ring[i][1]);
        out += (i === 0 ? 'M' : 'L') + px.toFixed(2) + ' ' + py.toFixed(2);
      }
      return out + 'Z';
    }

    lineToSvgPath(line) {
      if (!line || line.length < 2) return '';
      let out = '';
      for (let i = 0; i < line.length; i++) {
        const [px, py] = this.toScreen(line[i][0], line[i][1]);
        out += (i === 0 ? 'M' : 'L') + px.toFixed(2) + ' ' + py.toFixed(2);
      }
      return out;
    }
  }

  const LM_CAT_COLORS = {
    山岳: '#6e5034',
    水系: '#2b6a8c',
    故城: '#9e3d2b',
    関津: '#b5452f',
    陵墓: '#6c4b7d',
    祠廟: '#b87d1e',
    古跡: '#5d554c',
  };

  const TANG_CAPITALS = new Set(['京兆府', '河南府', '太原府']);
  const SONG_CAPITALS = new Set(['開封府', '河南府']);
  const SONG_FU = new Set(['應天府', '大名府', '京兆府', '鳳翔府', '河中府', '江陵府', '成都府', '興元府']);

  class YuanheAtlasApp {
    constructor() {
      this.data = window.YUANHE_ATLAS_DATA;
      if (!this.data) {
        console.error('YUANHE_ATLAS_DATA が読み込まれていません');
        return;
      }
      if (this.data.meta && this.data.meta.song_calibrated_km_per_li) {
        SONG_LI_KM = Number(this.data.meta.song_calibrated_km_per_li) || SONG_LI_KM;
      }
      this.projector = new MercatorProjector(1000, 700, {
        west: 66,
        east: 142,
        south: 14,
        north: 55,
      });

      this.camera = { x: 0, y: 0, k: 1.0 };
      this.fontScale = 1.0;
      this.activeDaoId = 'ALL';
      this.displayMode = 'polity';
      this.compareFilter = 'both';
      this.activeLmCat = 'ALL';

      this.selectedPref = null;
      this.selectedCounty = null;
      this.selectedLandmark = null;
      this.selectedZhen = null;
      this.selectedSongPref = null;
      this.selectedSongDao = null;
      this._openCardType = null;

      this._hoveredEl = null;
      this._rafCamera = 0;
      this._detailTimer = 0;
      this._movingTimer = 0;
      this._viewportRect = null;
      this._dragged = false;

      this._indexData();
      this._cacheDom();
      this._initBaseMap();
      this._initDaoDock();
      this._bindEvents();
      this._applyModeLayers();
      this.renderAll();
      this.updateSidePane();
      this.updateLegend();
    }

    // ------------------------------------------------------------------
    // データ索引・射影キャッシュ
    // ------------------------------------------------------------------
    _indexData() {
      const data = this.data;
      const pr = this.projector;

      this.daoById = new Map();
      this.zhenById = new Map();
      this.prefByName = new Map();
      this.prefById = new Map();
      this.countiesByPref = new Map();
      this.landmarksByPref = new Map();
      this.landmarksByCounty = new Map();
      this.edgesBySource = new Map();
      this.songPrefByName = new Map();
      this.songPrefsByDao = new Map();
      this.songDaoById = new Map();
      this.songDaoIdByName = new Map();
      this.songEdgesBySource = new Map();
      this.songToTang = new Map();

      // 唐十道
      for (const d of data.daos || []) {
        let pathD = '';
        for (const r of d.rings || []) pathD += pr.ringToSvgPath(r);
        d._pathD = pathD;
        if (d.anchor) {
          const [ax, ay] = pr.toScreen(d.anchor[0], d.anchor[1]);
          d._ax = ax;
          d._ay = ay;
        }
        this.daoById.set(d.id, d);
      }

      // 節度使・觀察使など43鎮
      for (const z of data.zhen || []) {
        const r = z.hull || [];
        z._pathD = r.length ? pr.ringToSvgPath(r) : '';
        if (z.anchor) {
          const [zx, zy] = pr.toScreen(z.anchor[0], z.anchor[1]);
          z._zx = zx;
          z._zy = zy;
        }
        this.zhenById.set(z.id, z);
      }

      // 唐州府
      for (const p of data.prefectures || []) {
        const [sx, sy] = pr.toScreen(p.coord[0], p.coord[1]);
        p._sx = sx;
        p._sy = sy;
        let pathD = '';
        for (const r of p.rings || []) pathD += pr.ringToSvgPath(r);
        p._pathD = pathD;
        this.prefByName.set(p.name, p);
        if (p.short && !this.prefByName.has(p.short)) this.prefByName.set(p.short, p);
        this.prefById.set(p.id, p);
        this.countiesByPref.set(p.name, []);
        this.landmarksByPref.set(p.name, []);
        this.edgesBySource.set(p.name, []);
        if (p.song) {
          if (p.song.coord) {
            const [ssx, ssy] = pr.toScreen(p.song.coord[0], p.song.coord[1]);
            p.song._sx = ssx;
            p.song._sy = ssy;
          }
          this.songToTang.set(p.song.name, p);
        }
      }
      // 都・府の別名
      if (this.prefByName.has('京兆府')) {
        this.prefByName.set('長安', this.prefByName.get('京兆府'));
        this.prefByName.set('西京', this.prefByName.get('京兆府'));
        this.prefByName.set('上都', this.prefByName.get('京兆府'));
      }
      if (this.prefByName.has('河南府')) {
        this.prefByName.set('東都', this.prefByName.get('河南府'));
      }
      if (this.prefByName.has('太原府')) {
        this.prefByName.set('北都', this.prefByName.get('太原府'));
      }

      // 八到里程エッジ（唐）
      for (const e of data.edges || []) {
        if (e.source_coord && e.target_coord) {
          const [x1, y1] = pr.toScreen(e.source_coord[0], e.source_coord[1]);
          const [x2, y2] = pr.toScreen(e.target_coord[0], e.target_coord[1]);
          e._x1 = x1;
          e._y1 = y1;
          e._x2 = x2;
          e._y2 = y2;
        }
        const list = this.edgesBySource.get(e.source);
        if (list) list.push(e);
      }

      // 管轄県
      for (let i = 0; i < data.counties.length; i++) {
        const c = data.counties[i];
        c._idx = i;
        if (c.coord) {
          const [sx, sy] = pr.toScreen(c.coord[0], c.coord[1]);
          c._sx = sx;
          c._sy = sy;
        }
        const list = this.countiesByPref.get(c.prefecture);
        if (list) list.push(c);
      }

      // 山川古跡（タプル [name, cat, county, state, dao_id, vol, dir, li, lon, lat, desc]）
      const rawLms = data.landmarks || [];
      for (let i = 0; i < rawLms.length; i++) {
        let lm = rawLms[i];
        if (Array.isArray(lm)) {
          lm = {
            n: lm[0],
            c: lm[1],
            cnty: lm[2],
            p: lm[3],
            daoId: lm[4],
            vol: lm[5],
            dir: lm[6],
            li: lm[7],
            lon: lm[8],
            lat: lm[9],
            desc: lm[10] || '',
            desc_ja: lm[11] || '',
          };
        }
        lm.idx = i;
        if (!lm.daoId) lm.daoId = lm.dao_id || '';
        if (lm.lon == null && lm.xy) {
          lm.lon = lm.xy[0];
          lm.lat = lm.xy[1];
        }
        const [sx, sy] = pr.toScreen(lm.lon, lm.lat);
        lm._sx = sx;
        lm._sy = sy;
        rawLms[i] = lm;
        const pl = this.landmarksByPref.get(lm.p);
        if (pl) pl.push(lm);
        const ckey = `${lm.p}|${lm.cnty}`;
        if (!this.landmarksByCounty.has(ckey)) this.landmarksByCounty.set(ckey, []);
        this.landmarksByCounty.get(ckey).push(lm);
      }

      // 北宋側：十三道・州府・四至八到
      for (const sd of data.song_daos || []) {
        let pathD = '';
        for (const r of sd.rings || []) pathD += pr.ringToSvgPath(r);
        sd._pathD = pathD;
        sd._ringCount = (sd.rings || []).length;
        if (sd.anchor) {
          const [sx, sy] = pr.toScreen(sd.anchor[0], sd.anchor[1]);
          sd._ax = sx;
          sd._ay = sy;
        }
        this.songDaoById.set(sd.id, sd);
        this.songDaoIdByName.set(sd.name, sd.id);
        this.songPrefsByDao.set(sd.id, []);
      }
      for (const sp of data.song_prefs || []) {
        let pathD = '';
        for (const r of sp.rings || []) pathD += pr.ringToSvgPath(r);
        sp._pathD = pathD;
        sp._ringCount = (sp.rings || []).length;
        const [sx, sy] = pr.toScreen(sp.coord[0], sp.coord[1]);
        sp._sx = sx;
        sp._sy = sy;
        this.songPrefByName.set(sp.name, sp);
        const list = this.songPrefsByDao.get(sp.dao_id);
        if (list) list.push(sp);
        this.songEdgesBySource.set(sp.name, []);
      }
      for (let i = 0; i < (data.song_edges || []).length; i++) {
        const arr = data.song_edges[i];
        const se = {
          source: arr[0],
          target: arr[1],
          direction: arr[2],
          distance_li: arr[3],
          geodesic_km: arr[6],
          tortuosity: arr[7],
          dao: arr[8],
        };
        const [x1, y1] = pr.toScreen(arr[4][0], arr[4][1]);
        const [x2, y2] = pr.toScreen(arr[5][0], arr[5][1]);
        se._x1 = x1;
        se._y1 = y1;
        se._x2 = x2;
        se._y2 = y2;
        data.song_edges[i] = se;
        const list = this.songEdgesBySource.get(se.source);
        if (list) list.push(se);
      }
    }

    _cacheDom() {
      this.workspaceBody = document.getElementById('workspace-body');
      this.viewportFrame = document.getElementById('viewport-frame');
      this.svg = document.getElementById('atlas-svg');
      this.cameraRig = document.getElementById('camera-rig');
      this.grpTerrain = document.getElementById('grp-terrain');
      this.grpProvinces = document.getElementById('grp-provinces');
      this.grpProvNames = document.getElementById('grp-prov-names');
      this.grpRivers = document.getElementById('grp-rivers');
      this.grpDaos = document.getElementById('grp-daos');
      this.grpZhen = document.getElementById('grp-zhen');
      this.grpSongDaos = document.getElementById('grp-song-daos');
      this.grpSongPrefs = document.getElementById('grp-song-prefs');
      this.grpPrefectures = document.getElementById('grp-prefectures');
      this.grpNetwork = document.getElementById('grp-network');
      this.grpSongNetwork = document.getElementById('grp-song-network');
      this.grpHouseholds = document.getElementById('grp-households');
      this.grpCounties = document.getElementById('grp-counties');
      this.grpLandmarks = document.getElementById('grp-landmarks');
      this.grpSettlements = document.getElementById('grp-settlements');
      this.grpSongSettlements = document.getElementById('grp-song-settlements');
      this.grpActiveRays = document.getElementById('grp-active-rays');

      this.hoverTip = document.getElementById('hover-tip');
      this.genCard = document.getElementById('genealogy-card');
      this.genKicker = document.getElementById('txt-genealogy-kicker');
      this.genHeading = document.getElementById('genealogy-heading');
      this.genSub = document.getElementById('genealogy-sub');
      this.genBody = document.getElementById('genealogy-body');

      this.chkDaos = document.getElementById('chk-daos');
      this.chkZhen = document.getElementById('chk-zhen');
      this.chkPrefectures = document.getElementById('chk-prefectures');
      this.chkSettlements = document.getElementById('chk-settlements');
      this.chkNetwork = document.getElementById('chk-network');
      this.chkCounties = document.getElementById('chk-counties');
      this.chkLandmarks = document.getElementById('chk-landmarks');
      this.chkSongDaos = document.getElementById('chk-song-daos');
      this.chkSongPrefs = document.getElementById('chk-song-prefs');
      this.chkSongSettlements = document.getElementById('chk-song-settlements');
      this.chkSongNetwork = document.getElementById('chk-song-network');
      this.chkTerrain = document.getElementById('chk-terrain');
      this.chkProvinces = document.getElementById('chk-provinces');
      this.chkProvNames = document.getElementById('chk-prov-names');

      this.compareBar = document.getElementById('compare-bar');
      this.lmCatBar = document.getElementById('lm-cat-bar');
      this.allCheckboxes = [
        this.chkDaos, this.chkZhen, this.chkPrefectures, this.chkSettlements,
        this.chkNetwork, this.chkCounties, this.chkLandmarks,
        this.chkSongDaos, this.chkSongPrefs, this.chkSongSettlements, this.chkSongNetwork,
        this.chkTerrain, this.chkProvinces, this.chkProvNames,
      ].filter(Boolean);
    }

    _initBaseMap() {
      // 宋州府ポリゴンは唐州府の上に重ね、比較モードでクリック・ホバー可能にする
      if (this.grpSongPrefs && this.grpPrefectures && this.grpSongPrefs.parentNode) {
        this.grpPrefectures.parentNode.insertBefore(this.grpSongPrefs, this.grpPrefectures.nextSibling);
      }
      // 宋側四至八到用の青い矢印マーカー
      const defs = this.svg.querySelector('defs');
      if (defs && !document.getElementById('arrow-song')) {
        defs.insertAdjacentHTML(
          'beforeend',
          '<marker id="arrow-song" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#2e5f85" /></marker>'
        );
      }

      // 1. 現代省界
      const provs = window.PROVINCE_OUTLINES || [];
      let provPaths = '';
      let provLabels = '';
      for (const p of provs) {
        let d = '';
        const rings = p.rings || [];
        const flatRings = [];
        for (const item of rings) {
          // 省界データは [polygon[ring[point]]] の4階層、河川・湖沼は [ring[point]] の3階層
          if (Array.isArray(item && item[0] && item[0][0])) {
            for (const rr of item) flatRings.push(rr);
          } else {
            flatRings.push(item);
          }
        }
        for (const r of flatRings) d += this.projector.ringToSvgPath(r);
        if (d) {
          provPaths += `<path class="province-path" d="${d}" fill="none" stroke="#ffffff" stroke-opacity="0.92" stroke-width="1.35" stroke-linejoin="round" vector-effect="non-scaling-stroke" pointer-events="none"/>`;
        }
        if (p.hub) {
          const [hx, hy] = this.projector.toScreen(p.hub[0], p.hub[1]);
          provLabels += `<g transform="translate(${hx.toFixed(1)},${hy.toFixed(1)})" pointer-events="none"><g class="inv-scale"><text x="0" y="0" text-anchor="middle" font-size="9.5" fill="rgba(90,80,70,0.45)">${escHtml(p.title)}</text></g></g>`;
        }
      }
      this.grpProvinces.innerHTML = provPaths;
      this.grpProvNames.innerHTML = provLabels;

      // 2. 河川・湖沼（唐代頃の基準として年=813で近似）
      const hydro = window.HYDRO_DATA;
      if (hydro) {
        let hHtml = '';
        const yr = 813;
        for (const l of hydro.lakes || []) {
          if ((l.appear != null && yr < l.appear) || (l.vanish != null && yr >= l.vanish)) continue;
          let d = '';
          for (const r of l.rings || []) d += this.projector.ringToSvgPath(r);
          if (d) {
            hHtml += `<path class="hydro-lake${l.rank === 1 ? ' rank-major' : ''}" d="${d}" fill="rgba(116,162,178,0.42)" stroke="rgba(75,126,145,0.55)" stroke-width="0.5" vector-effect="non-scaling-stroke"/>`;
          }
        }
        for (const r of hydro.rivers || []) {
          if ((r.appear != null && yr < r.appear) || (r.vanish != null && yr >= r.vanish)) continue;
          let d = '';
          for (const ln of r.lines || []) d += this.projector.lineToSvgPath(ln);
          if (d) {
            const sw = r.rank === 1 ? 1.35 : 0.8;
            const op = r.rank === 1 ? 0.68 : 0.45;
            hHtml += `<path class="hydro-river" d="${d}" fill="none" stroke="rgba(68,122,148,${op})" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>`;
          }
        }
        this.grpRivers.innerHTML = hHtml;
      }
    }

    _initDaoDock() {
      const dock = document.getElementById('dao-dock-list');
      let html = `<button type="button" class="dao-pill-btn is-active" data-dao="ALL"><span class="dao-dot" style="background:#b5452f"></span>十道総覧</button>`;
      for (const d of this.data.daos) {
        const isMiss = !!d.is_missing_dao;
        const count = isMiss ? ' (欠巻)' : (d.prefecture_count ? ` (${d.prefecture_count})` : '');
        const tip = isMiss
          ? `${d.name}（${d.vols}・${d.missing_note || '全巻欠落'}）`
          : `${d.name}（${d.vols}${d.missing_note ? '・' + d.missing_note : ''}）`;
        html += `<button type="button" class="dao-pill-btn${isMiss ? ' is-missing-dao' : ''}" data-dao="${escHtml(d.id)}" title="${escHtml(tip)}"><span class="dao-dot" style="background:${escHtml(d.tint || '#888')}${isMiss ? ';opacity:0.45' : ''}"></span>${escHtml(d.short || d.name)}${count}</button>`;
      }
      dock.innerHTML = html;
      dock.addEventListener('click', (e) => {
        const btn = e.target.closest('.dao-pill-btn');
        if (btn) this.selectDao(btn.dataset.dao, true);
      });
    }

    _markCameraMoving() {
      this.viewportFrame.classList.add('is-camera-moving');
      this.hoverTip.classList.add('is-hidden');
      if (this._movingTimer) clearTimeout(this._movingTimer);
      this._movingTimer = setTimeout(() => {
        this.viewportFrame.classList.remove('is-camera-moving');
        this._viewportRect = null;
      }, 140);
    }

    _scheduleDynamicLayers(delayMs = 70) {
      if (this._detailTimer) clearTimeout(this._detailTimer);
      this._detailTimer = setTimeout(() => {
        this._detailTimer = 0;
        // ズーム変化時は州府ラベルの間引き・衝突回避を再計算
        if (this._settlementK !== this.camera.k) {
          this.renderSettlementsLayer();
          this.renderSongSettlementsLayer();
        }
        this.renderDynamicDetailLayers();
        this._refreshActiveRays();
      }, delayMs);
    }

    _tangDaoVisible() {
      return !(this.displayMode === 'compare' && this.compareFilter === 'song');
    }

    _songVisible() {
      if (this.displayMode === 'compare' && this.compareFilter === 'tang') return false;
      return true;
    }

    _songDaoVisible(songDaoId) {
      if (!this._songVisible()) return false;
      if (this.activeDaoId !== 'ALL') {
        const tangId = (this.data.song_to_tang_dao || {})[songDaoId] || (this.songDaoById.get(songDaoId) || {}).tang_dao_id;
        return tangId === this.activeDaoId;
      }
      return true;
    }

    _songEdgeDaoId(se) {
      return this.songDaoIdByName.get(se.dao) || null;
    }

    _songPrefVisible(sp) {
      return this._songDaoVisible(sp.dao_id);
    }

    // ------------------------------------------------------------------
    // イベント・カメラ・表示モード
    // ------------------------------------------------------------------
    _bindEvents() {
      // --- パン（ドラッグ移動） ---
      let isDragging = false;
      let svgRect = null;
      let lastX = 0;
      let lastY = 0;

      this.svg.addEventListener('mousedown', (e) => {
        if (e.button !== 0) return;
        isDragging = true;
        this._dragged = false;
        lastX = e.clientX;
        lastY = e.clientY;
        svgRect = this.svg.getBoundingClientRect();
        this.svg.style.cursor = 'grabbing';
      });

      window.addEventListener(
        'mousemove',
        (e) => {
          if (!isDragging) return;
          const dx = e.clientX - lastX;
          const dy = e.clientY - lastY;
          if (!this._dragged && Math.hypot(dx, dy) > 3) {
            this._dragged = true;
            this._markCameraMoving();
          }
          lastX = e.clientX;
          lastY = e.clientY;
          const rect = svgRect || this.svg.getBoundingClientRect();
          const scaleX = 1000 / rect.width;
          const scaleY = 700 / rect.height;
          this.camera.x += dx * scaleX;
          this.camera.y += dy * scaleY;
          if (!this._rafCamera) {
            this._rafCamera = requestAnimationFrame(() => {
              this._rafCamera = 0;
              this._applyCamera();
            });
          }
        },
        { passive: true }
      );

      window.addEventListener('mouseup', () => {
        if (!isDragging) return;
        isDragging = false;
        svgRect = null;
        this.svg.style.cursor = '';
        if (this._dragged) {
          this._scheduleDynamicLayers(20);
        }
      });

      // --- ホイール拡大縮小（カーソル位置基準） ---
      this.svg.addEventListener(
        'wheel',
        (e) => {
          e.preventDefault();
          this._markCameraMoving();
          const rect = this._viewportRect || (this._viewportRect = this.svg.getBoundingClientRect());
          const mx = ((e.clientX - rect.left) / rect.width) * 1000;
          const my = ((e.clientY - rect.top) / rect.height) * 700;
          const factor = e.deltaY < 0 ? 1.24 : 1 / 1.24;
          const nextK = Math.max(0.85, Math.min(120.0, this.camera.k * factor));
          const ratio = nextK / this.camera.k;
          this.camera.x = mx - (mx - this.camera.x) * ratio;
          this.camera.y = my - (my - this.camera.y) * ratio;
          this.camera.k = nextK;
          if (!this._rafCamera) {
            this._rafCamera = requestAnimationFrame(() => {
              this._rafCamera = 0;
              this._applyCamera();
            });
          }
          this._scheduleDynamicLayers(75);
        },
        { passive: false }
      );

      // --- SVG 内クリック（委譲） ---
      this.svg.addEventListener('click', (e) => {
        if (this._dragged) return;
        const target = e.target.closest(
          '[data-dao-id], [data-zhen-id], [data-pref-id], [data-song-pref-id], [data-cnty-idx], [data-lm-idx]'
        );
        if (!target) return;
        const ds = target.dataset;
        if (ds.daoId) {
          this.selectDao(ds.daoId, true);
        } else if (ds.zhenId) {
          const z = this.zhenById.get(ds.zhenId);
          if (z) this.openZhenDetail(z, false);
        } else if (ds.prefId) {
          const p = this.prefById.get(ds.prefId);
          if (p) this.openPrefectureDetail(p, false);
        } else if (ds.songPrefId) {
          const sp = this.songPrefByName.get(ds.songPrefId);
          if (sp) this.openSongPrefDetail(sp, false);
        } else if (ds.cntyIdx != null) {
          const c = this.data.counties[Number(ds.cntyIdx)];
          if (c) this.openCountyDetail(c, true);
        } else if (ds.lmIdx != null) {
          const lm = this.data.landmarks[Number(ds.lmIdx)];
          if (lm) this.openLandmarkDetail(lm, true);
        }
      });

      // --- SVG 内ホバー（委譲） ---
      const HOVER_SEL =
        '.pref-poly, .pref-node, .hh-bubble, .song-pref-poly, .song-pref-node, .cnty-node, .lm-node, .dao-poly, .dao-label-node, .song-dao-poly, .song-dao-label-node, .zhen-poly, .zhen-label-node';
      this.svg.addEventListener(
        'mousemove',
        (e) => {
          if (isDragging) return;
          const target = e.target.closest(HOVER_SEL);
          if (!target) {
            if (this._hoveredEl) {
              this._hoveredEl = null;
              this.hoverTip.classList.add('is-hidden');
            }
            return;
          }
          if (target !== this._hoveredEl) {
            this._hoveredEl = target;
            const html = this._hoverHtmlFor(target);
            if (html) this._showHoverTip(e, html);
            else this.hoverTip.classList.add('is-hidden');
          } else {
            this._moveHoverTip(e);
          }
        },
        { passive: true }
      );

      this.svg.addEventListener('mouseleave', () => {
        this._hoveredEl = null;
        this.hoverTip.classList.add('is-hidden');
      });

      // --- カメラ操作ボタン ---
      document.getElementById('act-reset-camera').addEventListener('click', () => this.selectDao('ALL', true));
      const btnZoomIn = document.getElementById('act-zoom-in');
      const btnZoomOut = document.getElementById('act-zoom-out');
      if (btnZoomIn) btnZoomIn.addEventListener('click', () => this.zoomByFactor(1.45));
      if (btnZoomOut) btnZoomOut.addEventListener('click', () => this.zoomByFactor(1 / 1.45));
      document.getElementById('act-home').addEventListener('click', (e) => {
        e.preventDefault();
        this.selectDao('ALL', true);
      });
      document.getElementById('polity-backbar').addEventListener('click', () => this.selectDao('ALL', true));

      // --- 十道の前後移動 ---
      const daoOrder = ['ALL', ...this.data.daos.map((d) => d.id)];
      document.getElementById('act-vol-prev').addEventListener('click', () => {
        const idx = daoOrder.indexOf(this.activeDaoId);
        const nextIdx = (idx - 1 + daoOrder.length) % daoOrder.length;
        this.selectDao(daoOrder[nextIdx], true);
      });
      document.getElementById('act-vol-next').addEventListener('click', () => {
        const idx = daoOrder.indexOf(this.activeDaoId);
        const nextIdx = (idx + 1) % daoOrder.length;
        this.selectDao(daoOrder[nextIdx], true);
      });

      // --- 表示モード切替 ---
      document.querySelectorAll('.mode-switch-btn').forEach((btn) => {
        btn.addEventListener('click', () => this.setMode(btn.dataset.mode));
      });

      // --- 山川古跡カテゴリ ---
      document.querySelectorAll('.lm-cat-pill').forEach((btn) => {
        btn.addEventListener('click', () => {
          document.querySelectorAll('.lm-cat-pill').forEach((b) => b.classList.remove('is-active'));
          btn.classList.add('is-active');
          this.activeLmCat = btn.dataset.cat;
          this.renderDynamicDetailLayers();
          this.updateLegend();
        });
      });

      // --- 唐宋比較バー（重ねる／唐のみ／宋のみ） ---
      document.querySelectorAll('.cmp-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          this.compareFilter = btn.dataset.cmp;
          document.querySelectorAll('.cmp-btn').forEach((b) => b.classList.toggle('is-active', b.dataset.cmp === this.compareFilter));
          this.renderAll();
          this.updateLegend();
        });
      });

      // --- レイヤーポップオーバー ---
      const btnLayers = document.getElementById('act-layers-menu');
      const popLayers = document.getElementById('layers-popover');
      btnLayers.addEventListener('click', (e) => {
        e.stopPropagation();
        const hidden = popLayers.classList.toggle('is-hidden');
        btnLayers.setAttribute('aria-expanded', String(!hidden));
        btnLayers.classList.toggle('is-active', !hidden);
      });
      document.addEventListener('click', (e) => {
        if (!popLayers.contains(e.target) && e.target !== btnLayers && !btnLayers.contains(e.target)) {
          popLayers.classList.add('is-hidden');
          btnLayers.classList.remove('is-active');
          btnLayers.setAttribute('aria-expanded', 'false');
        }
        const searchBox = document.getElementById('map-search-box');
        const resList = document.getElementById('map-search-results');
        if (searchBox && !searchBox.contains(e.target)) resList.classList.add('is-hidden');
      });

      // --- 各レイヤーのチェックボックス ---
      this.allCheckboxes.forEach((chk) => {
        chk.addEventListener('change', () => {
          this._syncBaseLayerClasses();
          this.renderAll();
          this.updateLegend();
        });
      });

      // --- サイドパネル折りたたみ ---
      const btnPane = document.getElementById('act-toggle-pane');
      btnPane.addEventListener('click', () => {
        const collapsed = this.workspaceBody.classList.toggle('is-pane-collapsed');
        const arrow = btnPane.querySelector('.tp-arrow');
        const label = btnPane.querySelector('.tp-label');
        if (arrow) arrow.textContent = collapsed ? '‹' : '›';
        if (label) label.textContent = collapsed ? '開く' : '全図';
        btnPane.title = collapsed ? '側欄を開く' : '側欄を折りたたんで全図表示';
        this._viewportRect = null;
        this._scheduleDynamicLayers(30);
      });

      // --- 詳細カード ---
      document.getElementById('act-close-genealogy').addEventListener('click', () => this._closeCard());
      const expandCardBtn = document.getElementById('act-expand-genealogy');
      expandCardBtn.addEventListener('click', () => {
        const expanded = this.genCard.classList.toggle('is-sheet-expanded');
        expandCardBtn.classList.toggle('is-active', expanded);
        expandCardBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
        expandCardBtn.title = expanded ? 'パネルを元の大きさに戻す' : 'パネルを拡大';
      });

      // --- データモーダル ---
      const modalWrap = document.getElementById('pipeline-modal-wrap');
      document.getElementById('act-data-modal').addEventListener('click', () => {
        modalWrap.classList.remove('is-hidden');
      });
      document.getElementById('act-close-modal').addEventListener('click', () => {
        modalWrap.classList.add('is-hidden');
      });
      modalWrap.addEventListener('click', (e) => {
        if (e.target === modalWrap) modalWrap.classList.add('is-hidden');
      });

      // --- 詳細カード内のタグ・ボタン（委譲） ---
      this.genBody.addEventListener('click', (e) => {
        const el = e.target.closest('[data-act]');
        if (!el) return;
        e.preventDefault();
        const ds = el.dataset;
        const act = ds.act;
        if (act === 'dao') {
          this.selectDao(ds.daoId, true);
        } else if (act === 'zhen') {
          const z = this.zhenById.get(ds.zhenId);
          if (z) this.openZhenDetail(z, true);
        } else if (act === 'pref') {
          const p = this.prefById.get(ds.prefId);
          if (p) this.openPrefectureDetail(p, true);
        } else if (act === 'county') {
          const c = this.data.counties[Number(ds.cntyIdx)];
          if (c) this.openCountyDetail(c, true);
        } else if (act === 'lm') {
          const lm = this.data.landmarks[Number(ds.lmIdx)];
          if (lm) this.openLandmarkDetail(lm, true);
        } else if (act === 'song-pref') {
          const sp = this.songPrefByName.get(ds.songPrefName);
          if (sp) this.openSongPrefDetail(sp, true);
        } else if (act === 'song-dao') {
          const sd = this.songDaoById.get(ds.songDaoId);
          if (sd) this.openSongDaoDetail(sd, true);
        } else if (act === 'close') {
          this._closeCard();
        }
      });

      // --- 検索 ---
      const inpSearch = document.getElementById('inp-map-search');
      const resList = document.getElementById('map-search-results');
      inpSearch.addEventListener('input', () => {
        const q = inpSearch.value.trim();
        if (!q) {
          resList.classList.add('is-hidden');
          return;
        }
        this._runSearch(q, resList);
      });
      inpSearch.addEventListener('focus', () => {
        if (inpSearch.value.trim()) this._runSearch(inpSearch.value.trim(), resList);
      });

      // --- 文字サイズ ---
      const inpFont = document.getElementById('inp-font-scale');
      const btnFontDec = document.getElementById('act-font-dec');
      const btnFontInc = document.getElementById('act-font-inc');
      const lblFont = document.getElementById('lbl-font-scale');
      let initPct = 100;
      try {
        const saved = Number(localStorage.getItem('yuanhe_font_scale'));
        if (saved >= 50 && saved <= 180) initPct = saved;
      } catch (_) {}
      this.setFontScale(initPct, false);

      if (inpFont) {
        inpFont.addEventListener('input', () => this.setFontScale(Number(inpFont.value), true));
      }
      if (btnFontDec) {
        btnFontDec.addEventListener('click', () => this.setFontScale(Math.round(this.fontScale * 100) - 10, true));
      }
      if (btnFontInc) {
        btnFontInc.addEventListener('click', () => this.setFontScale(Math.round(this.fontScale * 100) + 10, true));
      }
      if (lblFont) {
        lblFont.addEventListener('click', () => this.setFontScale(100, true));
      }

      // --- Esc キー ---
      document.addEventListener('keydown', (e) => {
        if (e.key !== 'Escape') return;
        if (!modalWrap.classList.contains('is-hidden')) {
          modalWrap.classList.add('is-hidden');
          return;
        }
        if (!popLayers.classList.contains('is-hidden')) {
          popLayers.classList.add('is-hidden');
          btnLayers.classList.remove('is-active');
          btnLayers.setAttribute('aria-expanded', 'false');
          return;
        }
        if (!resList.classList.contains('is-hidden')) {
          resList.classList.add('is-hidden');
          return;
        }
        if (!this.genCard.classList.contains('is-hidden')) this._closeCard();
      });
    }

    _syncBaseLayerClasses() {
      this.grpTerrain.classList.toggle('is-hidden', !this.chkTerrain.checked);
      this.grpRivers.classList.toggle('is-hidden', !this.chkTerrain.checked);
      this.svg.classList.toggle('terrain-active', this.chkTerrain.checked);
      this.grpProvinces.classList.toggle('is-hidden', !this.chkProvinces.checked);
      this.grpProvNames.classList.toggle('is-hidden', !this.chkProvNames.checked);
    }

    setFontScale(pct, rerender = true) {
      const clamped = Math.max(50, Math.min(180, Math.round(pct / 5) * 5));
      this.fontScale = clamped / 100;
      this.svg.style.setProperty('--text-scale', this.fontScale.toFixed(3));
      document.documentElement.style.setProperty('--text-scale', this.fontScale.toFixed(3));
      const inpFont = document.getElementById('inp-font-scale');
      const lblFont = document.getElementById('lbl-font-scale');
      if (inpFont) inpFont.value = String(clamped);
      if (lblFont) lblFont.textContent = `${clamped}%`;
      try {
        localStorage.setItem('yuanhe_font_scale', String(clamped));
      } catch (_) {}
      if (rerender) {
        if (!this._detailTimer) this.renderDynamicDetailLayers();
      }
    }

    _applyCamera() {
      const { x, y, k } = this.camera;
      this.cameraRig.setAttribute('transform', `translate(${x.toFixed(2)},${y.toFixed(2)}) scale(${k.toFixed(4)})`);
      const visualBoost = k > 1.0 ? Math.min(1.65, Math.pow(k, 0.24)) : 1.0;
      const invK = visualBoost / Math.max(1.0, k);
      this.svg.style.setProperty('--inv-k', invK.toFixed(5));
      const rawKm = 500 / k;
      const kmPerScreen = rawKm >= 10 ? Math.round(rawKm) : Number(rawKm.toFixed(1));
      const liPerScreen = Math.round(rawKm / TANG_LI_KM);
      const lbl = document.getElementById('scale-label-text');
      if (lbl) lbl.textContent = `${kmPerScreen} km (約${liPerScreen.toLocaleString('ja-JP')}唐里)`;
    }

    zoomByFactor(factor) {
      const mx = 500;
      const my = 350;
      const nextK = Math.max(0.85, Math.min(120.0, this.camera.k * factor));
      const ratio = nextK / this.camera.k;
      this.camera.x = mx - (mx - this.camera.x) * ratio;
      this.camera.y = my - (my - this.camera.y) * ratio;
      this.camera.k = nextK;
      this._applyCamera();
      if (this._settlementK !== this.camera.k) {
        this.renderSettlementsLayer();
        this.renderSongSettlementsLayer();
      }
      this.renderDynamicDetailLayers();
      this._refreshActiveRays();
    }

    flyToGeo(lon, lat, targetK = 3.2) {
      const [sx, sy] = this.projector.toScreen(lon, lat);
      const nextK = Math.max(0.85, Math.min(120.0, targetK));
      this.camera.k = nextK;
      this.camera.x = 500 - sx * nextK;
      this.camera.y = 350 - sy * nextK;
      this._applyCamera();
      if (this._settlementK !== this.camera.k) {
        this.renderSettlementsLayer();
        this.renderSongSettlementsLayer();
      }
      this.renderDynamicDetailLayers();
    }

    // ------------------------------------------------------------------
    // 表示モード
    // ------------------------------------------------------------------
    setMode(mode) {
      const entering = this.displayMode !== mode;
      this.displayMode = mode;
      if (entering && mode === 'compare') this.compareFilter = 'both';
      document.querySelectorAll('.mode-switch-btn').forEach((b) => {
        b.classList.toggle('is-active', b.dataset.mode === mode);
      });
      document.querySelectorAll('.cmp-btn').forEach((b) => {
        b.classList.toggle('is-active', b.dataset.cmp === this.compareFilter);
      });
      this.compareBar.classList.toggle('is-hidden', mode !== 'compare');
      this.lmCatBar.classList.toggle('is-hidden', mode !== 'landmarks');
      this._applyModeLayers();
      this.renderAll();
      this.updateLegend();
    }

    _applyModeLayers() {
      const set = (chk, v) => {
        if (chk) chk.checked = !!v;
      };
      const cfg = {
        polity: { daos: 1, zhen: 0, prefs: 1, settlements: 1, network: 0, counties: 0, landmarks: 0, songDaos: 0, songPrefs: 0, songSettlements: 0, songNetwork: 0 },
        compare: { daos: 1, zhen: 0, prefs: 1, settlements: 1, network: 0, counties: 0, landmarks: 0, songDaos: 1, songPrefs: 1, songSettlements: 1, songNetwork: 0 },
        household: { daos: 0, zhen: 0, prefs: 1, settlements: 1, network: 0, counties: 0, landmarks: 0, songDaos: 0, songPrefs: 0, songSettlements: 0, songNetwork: 0 },
        network: { daos: 0, zhen: 0, prefs: 1, settlements: 1, network: 1, counties: 0, landmarks: 0, songDaos: 0, songPrefs: 0, songSettlements: 0, songNetwork: 1 },
        landmarks: { daos: 0, zhen: 0, prefs: 1, settlements: 1, network: 0, counties: 0, landmarks: 1, songDaos: 0, songPrefs: 0, songSettlements: 0, songNetwork: 0 },
      }[this.displayMode] || {};
      set(this.chkDaos, cfg.daos);
      set(this.chkZhen, cfg.zhen);
      set(this.chkPrefectures, cfg.prefs);
      set(this.chkSettlements, cfg.settlements);
      set(this.chkNetwork, cfg.network);
      set(this.chkCounties, cfg.counties);
      set(this.chkLandmarks, cfg.landmarks);
      set(this.chkSongDaos, cfg.songDaos);
      set(this.chkSongPrefs, cfg.songPrefs);
      set(this.chkSongSettlements, cfg.songSettlements);
      set(this.chkSongNetwork, cfg.songNetwork);
    }

    _clearSelection() {
      this.selectedPref = null;
      this.selectedCounty = null;
      this.selectedLandmark = null;
      this.selectedZhen = null;
      this.selectedSongPref = null;
      this.selectedSongDao = null;
      this._openCardType = null;
      this.genCard.classList.add('is-hidden');
      this.grpActiveRays.innerHTML = '';
      if (this._settlementK != null) {
        this.renderSettlementsLayer();
        this.renderSongSettlementsLayer();
      }
    }

    _closeCard() {
      this._clearSelection();
      this.renderPrefectures();
      this.renderSongPrefs();
      this.renderDynamicDetailLayers();
    }

    selectDao(daoId, fly = true) {
      if (daoId !== 'ALL' && !this.daoById.has(daoId)) return;
      this.activeDaoId = daoId;
      this._clearSelection();
      document.querySelectorAll('.dao-pill-btn').forEach((b) => {
        b.classList.toggle('is-active', b.dataset.dao === daoId);
      });
      const backbar = document.getElementById('polity-backbar');
      const lblDao = document.getElementById('lbl-active-dao');
      if (daoId === 'ALL') {
        backbar.classList.add('is-hidden');
        lblDao.textContent = '全道総覧';
        if (fly) {
          this.camera = { x: 0, y: 0, k: 1.0 };
          this._applyCamera();
        }
      } else {
        backbar.classList.remove('is-hidden');
        const d = this.daoById.get(daoId);
        lblDao.textContent = d ? d.name : daoId;
        if (fly && d && d.anchor) {
          this.flyToGeo(d.anchor[0], d.anchor[1], 2.05);
        }
      }
      this.renderAll();
      this.updateSidePane();
      this.updateLegend();
      const activeBtn = document.querySelector('.dao-pill-btn.is-active');
      if (activeBtn && typeof activeBtn.scrollIntoView === 'function') {
        try {
          activeBtn.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        } catch (_) {}
      }
    }

    // ------------------------------------------------------------------
    // 地図レイヤー描画
    // ------------------------------------------------------------------
    renderAll() {
      this.renderDaos();
      this.renderZhen();
      this.renderSongDaos();
      this.renderPrefectures();
      this.renderSongPrefs();
      this.renderNetwork();
      this.renderSongNetwork();
      this.renderHouseholdsLayer();
      this.renderSettlementsLayer();
      this.renderSongSettlementsLayer();
      this.renderDynamicDetailLayers();
      this._refreshActiveRays();
    }

    _refreshActiveRays() {
      this.grpActiveRays.innerHTML = '';
      if (this.selectedPref && this._tangDaoVisible()) {
        this.renderActiveRays(this.selectedPref, true);
        if (this.selectedPref.song) {
          const sp = this.songPrefByName.get(this.selectedPref.song.name);
          if (sp) this.renderActiveSongRays(sp, true);
        }
      } else if (this.selectedSongPref && this._songVisible()) {
        this.renderActiveSongRays(this.selectedSongPref, true);
      }
    }

    renderDaos() {
      if (!this._tangDaoVisible() || !this.chkDaos.checked) {
        this.grpDaos.innerHTML = '';
        return;
      }
      let html = '';
      for (const d of this.data.daos) {
        if (!d._pathD) continue;
        if (this.activeDaoId !== 'ALL' && this.activeDaoId !== d.id) continue;
        const isSel = this.activeDaoId === d.id;
        const isMiss = !!d.is_missing_dao;
        const fillOp = isMiss ? (isSel ? 0.11 : 0.06) : (isSel ? 0.2 : 0.14);
        const dashAttr = isMiss ? ' stroke-dasharray="3 4"' : '';
        html += `<path class="dao-poly${isMiss ? ' is-missing-dao' : ''}" data-dao-id="${escHtml(d.id)}" d="${d._pathD}" fill="${escHtml(d.tint)}" fill-opacity="${fillOp}" stroke="${escHtml(d.tint)}" stroke-opacity="${isSel ? 0.92 : (isMiss ? 0.52 : 0.7)}"${dashAttr}${isSel ? ' stroke-width="2.0"' : ''} style="cursor:pointer"/>`;
        if (d._ax != null) {
          const labelTxt = isMiss ? `${d.name}（卷24欠巻）` : d.name;
          const labelSize = isMiss ? '12.5' : '15.5';
          html += `<g class="dao-label-node" data-dao-id="${escHtml(d.id)}" transform="translate(${d._ax.toFixed(1)},${d._ay.toFixed(1)})" style="cursor:pointer"><g class="inv-scale"><text x="0" y="0" text-anchor="middle" font-family="var(--calligraphy-stack)" font-size="${labelSize}" font-weight="700" fill="${escHtml(d.tint)}" stroke="rgba(251,248,241,0.82)" stroke-width="2.6" paint-order="stroke fill" opacity="${isMiss ? '0.72' : '0.86'}">${escHtml(labelTxt)}</text></g></g>`;
        }
      }
      this.grpDaos.innerHTML = html;
    }

    renderZhen() {
      if (!this._tangDaoVisible() || !this.chkZhen.checked) {
        this.grpZhen.innerHTML = '';
        return;
      }
      let html = '';
      for (const z of this.data.zhen) {
        if (this.activeDaoId !== 'ALL' && !(z.dao_ids || []).includes(this.activeDaoId)) continue;
        if (!z._pathD) continue;
        const tint = z.tint || '#8f4b35';
        html += `<path class="zhen-poly" data-zhen-id="${escHtml(z.id)}" d="${z._pathD}" fill="${escHtml(tint)}" style="cursor:pointer"/>`;
        html += `<path class="zhen-hull" d="${z._pathD}" stroke="${escHtml(tint)}" pointer-events="none"/>`;
        if (z._zx != null) {
          const label = z.short || z.name;
          html += `<g class="zhen-label-node" data-zhen-id="${escHtml(z.id)}" transform="translate(${z._zx.toFixed(1)},${z._zy.toFixed(1)})" style="cursor:pointer"><g class="inv-scale"><text class="zhen-label" x="0" y="0" text-anchor="middle" fill="${escHtml(tint)}">${escHtml(label)}</text></g></g>`;
        }
      }
      this.grpZhen.innerHTML = html;
    }

    renderPrefectures() {
      if (!this._tangDaoVisible() || !this.chkPrefectures.checked) {
        this.grpPrefectures.innerHTML = '';
        return;
      }
      let html = '';
      for (const p of this.data.prefectures) {
        if (this.activeDaoId !== 'ALL' && p.dao_id !== this.activeDaoId) continue;
        if (!p._pathD) continue;
        const dMeta = this.daoById.get(p.dao_id);
        const tint = dMeta ? dMeta.tint : '#8f4b32';
        const isSel = this.selectedPref && this.selectedPref.id === p.id;
        const estCls = p.coord_estimated ? ' is-estimated' : '';
        html += `<path class="pref-poly${isSel ? ' is-selected' : ''}${estCls}" data-pref-id="${escHtml(p.id)}" d="${p._pathD}" fill="${escHtml(tint)}" style="cursor:pointer"/>`;
      }
      this.grpPrefectures.innerHTML = html;
    }

    renderSongDaos() {
      if (!this._songVisible() || !this.chkSongDaos.checked) {
        this.grpSongDaos.innerHTML = '';
        return;
      }
      let html = '';
      for (const sd of this.data.song_daos) {
        if (!sd._pathD || !this._songDaoVisible(sd.id)) continue;
        html += `<path class="song-dao-poly" data-song-dao-id="${escHtml(sd.id)}" d="${sd._pathD}" fill="#2e5f85" style="cursor:pointer"/>`;
        if (sd._ax != null) {
          html += `<g class="song-dao-label-node" data-song-dao-id="${escHtml(sd.id)}" transform="translate(${sd._ax.toFixed(1)},${sd._ay.toFixed(1)})" style="cursor:pointer"><g class="inv-scale"><text x="0" y="0" text-anchor="middle" font-family="var(--serif-stack)" font-size="12.0" font-weight="700" fill="#1f496b" stroke="rgba(251,248,241,0.8)" stroke-width="2.4" paint-order="stroke fill" opacity="0.8">宋・${escHtml(sd.name)}</text></g></g>`;
        }
      }
      this.grpSongDaos.innerHTML = html;
    }

    renderSongPrefs() {
      if (!this._songVisible() || !this.chkSongPrefs.checked) {
        this.grpSongPrefs.innerHTML = '';
        return;
      }
      const selSongName =
        this.selectedPref && this.selectedPref.song
          ? this.selectedPref.song.name
          : this.selectedSongPref
          ? this.selectedSongPref.name
          : null;
      let html = '';
      for (const sp of this.data.song_prefs) {
        if (!sp._pathD || !this._songPrefVisible(sp)) continue;
        const isSel = selSongName === sp.name;
        html += `<path class="song-pref-poly${isSel ? ' is-selected' : ''}" data-song-pref-id="${escHtml(sp.name)}" d="${sp._pathD}" fill="#2e5f85" style="cursor:pointer"/>`;
      }
      this.grpSongPrefs.innerHTML = html;
    }

    renderNetwork() {
      const showNet = this.chkNetwork.checked || this.displayMode === 'network';
      if (!this._tangDaoVisible() || !showNet) {
        this.grpNetwork.innerHTML = '';
        return;
      }
      const isNetMode = this.displayMode === 'network';
      let html = '';
      for (const e of this.data.edges) {
        if (e._x1 == null || e._x2 == null) continue;
        if (this.activeDaoId !== 'ALL' && e.dao_id !== this.activeDaoId) continue;
        if (e.geodesic_km > 900 && !isNetMode) continue;
        let color = 'rgba(143, 75, 50, 0.26)';
        let sw = '0.9';
        if (isNetMode) {
          if (e.tortuosity >= 0.7 && e.tortuosity <= 1.35) color = 'rgba(46, 115, 87, 0.52)';
          else if (e.tortuosity < 0.7) color = 'rgba(46, 95, 133, 0.52)';
          else color = 'rgba(181, 69, 47, 0.55)';
          sw = '1.2';
        }
        html += `<line x1="${e._x1.toFixed(1)}" y1="${e._y1.toFixed(1)}" x2="${e._x2.toFixed(1)}" y2="${e._y2.toFixed(1)}" stroke="${color}" stroke-width="${sw}" vector-effect="non-scaling-stroke" pointer-events="none"/>`;
      }
      this.grpNetwork.innerHTML = html;
    }

    renderSongNetwork() {
      const showNet = this.chkSongNetwork.checked || this.displayMode === 'network';
      if (!this._songVisible() || !showNet) {
        this.grpSongNetwork.innerHTML = '';
        return;
      }
      const isNetMode = this.displayMode === 'network';
      let html = '';
      for (const e of this.data.song_edges) {
        if (!this._songDaoVisible(this._songEdgeDaoId(e))) continue;
        let color = 'rgba(46, 95, 133, 0.32)';
        if (isNetMode) {
          if (e.tortuosity >= 0.7 && e.tortuosity <= 1.35) color = 'rgba(46, 115, 87, 0.46)';
          else if (e.tortuosity < 0.7) color = 'rgba(46, 95, 133, 0.46)';
          else color = 'rgba(181, 69, 47, 0.46)';
        }
        html += `<line class="song-net-edge" x1="${e._x1.toFixed(1)}" y1="${e._y1.toFixed(1)}" x2="${e._x2.toFixed(1)}" y2="${e._y2.toFixed(1)}" stroke="${color}" stroke-width="${isNetMode ? 1.15 : 1.0}"/>`;
      }
      this.grpSongNetwork.innerHTML = html;
    }

    renderHouseholdsLayer() {
      if (this.displayMode !== 'household' || !this._tangDaoVisible()) {
        this.grpHouseholds.innerHTML = '';
        return;
      }
      const scaleR = (v) => Math.max(2.2, Math.sqrt(v) / 40 + 1.5);
      let html = '';
      for (const p of this.data.prefectures) {
        if (this.activeDaoId !== 'ALL' && p.dao_id !== this.activeDaoId) continue;
        const ky = p.kaiyuan_hu || 0;
        const yh = p.yuanhe_hu || 0;
        const so = p.song ? p.song.total || 0 : 0;
        if (!ky && !yh && !so) continue;
        const cx = p._sx.toFixed(1);
        const cy = p._sy.toFixed(1);
        html += `<g class="hh-bubble" data-pref-id="${escHtml(p.id)}" style="cursor:pointer">`;
        if (ky) {
          html += `<circle cx="${cx}" cy="${cy}" r="${scaleR(ky).toFixed(1)}" fill="rgba(217,138,60,0.16)" stroke="rgba(205,120,40,0.92)" stroke-width="1.25" vector-effect="non-scaling-stroke"/>`;
        }
        if (so && p.song) {
          html += `<circle cx="${cx}" cy="${cy}" r="${scaleR(so).toFixed(1)}" fill="rgba(46,95,133,0.28)" stroke="#2e5f85" stroke-width="1.15" stroke-dasharray="3 2" vector-effect="non-scaling-stroke"/>`;
        }
        if (yh) {
          html += `<circle cx="${cx}" cy="${cy}" r="${scaleR(yh).toFixed(1)}" fill="rgba(181,69,47,0.58)" stroke="#7d1e12" stroke-width="0.8" vector-effect="non-scaling-stroke"/>`;
        }
        html += `</g>`;
      }
      this.grpHouseholds.innerHTML = html;
    }

    _pickSettlementLabels(candidates, k, obstacles = []) {
      // 画面ピクセル相当の座標でラベル矩形の衝突回避を行い、優先度の高いラベルを残す。
      // candidates: { key, name, sx, sy, fSize, r, priority, force, weight, above }
      // 返り値: Map(key -> { dx, dy, anchor })。上→右→左→下の順に空き位置を探す。
      const visualBoost = k > 1.0 ? Math.min(1.65, Math.pow(k, 0.24)) : 1.0;
      const invK = visualBoost / Math.max(1.0, k);
      const eff = k * invK * (this.fontScale || 1.0);
      const sorted = candidates.slice().sort((a, b) =>
        (a.priority - b.priority) || ((b.weight || 0) - (a.weight || 0))
      );
      const boxes = obstacles.slice();
      const chosen = new Map();
      const placedBoxes = [];
      for (const c of sorted) {
        const above = c.above != null ? c.above : -(c.r + 2.6);
        const gap = c.r + 1.6;
        const opts = [
          { dx: 0, dy: above, anchor: 'middle' },
          { dx: gap, dy: c.fSize * 0.32, anchor: 'start' },
          { dx: -gap, dy: c.fSize * 0.32, anchor: 'end' },
          { dx: 0, dy: c.r + 2.6 + c.fSize * 0.72, anchor: 'middle' },
        ];
        const halfW = (c.name.length * c.fSize * 0.5 + 1.2) * eff;
        const halfH = c.fSize * 0.6 * eff;
        const boxFor = (o) => {
          const px = (c.sx * k) + o.dx * eff;
          const py = (c.sy * k) + o.dy * eff;
          let x1;
          let x2;
          if (o.anchor === 'middle') { x1 = px - halfW; x2 = px + halfW; }
          else if (o.anchor === 'start') { x1 = px; x2 = px + halfW * 2; }
          else { x1 = px - halfW * 2; x2 = px; }
          return { x1, x2, y1: py - halfH, y2: py + halfH };
        };
        let placed = null;
        for (const o of opts) {
          const box = boxFor(o);
          let hit = false;
          for (const b of boxes) {
            if (box.x1 < b.x2 && box.x2 > b.x1 && box.y1 < b.y2 && box.y2 > b.y1) { hit = true; break; }
          }
          if (!hit) {
            placed = { box, opt: o };
            break;
          }
        }
        if (!placed && c.force) {
          const o = opts[0];
          placed = { box: boxFor(o), opt: o };
        }
        if (placed) {
          boxes.push(placed.box);
          placedBoxes.push(placed.box);
          chosen.set(c.key, placed.opt);
        }
      }
      chosen._boxes = placedBoxes;
      return chosen;
    }

    renderSettlementsLayer() {
      this._settlementK = this.camera.k;
      this._tangLabelBoxes = [];
      if (!this._tangDaoVisible() || !this.chkSettlements.checked) {
        this.grpSettlements.innerHTML = '';
        return;
      }
      const k = this.camera.k;
      const showAllLabels = k >= 1.65;
      const items = [];
      const candidates = [];
      for (const p of this.data.prefectures) {
        if (this.activeDaoId !== 'ALL' && p.dao_id !== this.activeDaoId) continue;
        const isCap = TANG_CAPITALS.has(p.name);
        const isFu = !isCap && p.name.endsWith('府');
        const isSel = !!(this.selectedPref && (this.selectedPref === p || this.selectedPref.id === p.id));
        const r = isCap ? 4.0 : isFu ? 3.0 : 2.3;
        const fSize = isSel ? (isCap ? 11.6 : isFu ? 10.2 : 9.2) : (isCap ? 11.0 : isFu ? 9.6 : 8.5);
        const showLabel = showAllLabels || isCap || isFu || isSel;
        items.push({ p, isCap, isFu, isSel, r, fSize });
        if (showLabel) {
          candidates.push({
            key: p.id, name: p.name, sx: p._sx, sy: p._sy, fSize, r,
            priority: isSel ? 0 : isCap ? 1 : isFu ? 2 : 3,
            force: isSel,
            weight: (p.kaiyuan_hu || 0) + (p.yuanhe_hu || 0),
            above: -(r + 2.6),
          });
        }
      }
      const shown = this._pickSettlementLabels(candidates, k);
      this._tangLabelBoxes = shown._boxes || [];
      let html = '';
      for (const { p, isCap, isFu, isSel, r, fSize } of items) {
        const labelPos = shown.get(p.id);
        const isEst = !!p.coord_estimated;
        const fill = isSel ? '#b5452f' : isCap ? '#b5452f' : isFu ? '#8f3524' : (isEst ? '#fbf8f1' : '#3a322b');
        const strokeCol = isEst && !isSel ? '#6e5c4f' : '#fbf8f1';
        const strokeDash = isEst && !isSel ? ' stroke-dasharray="1.8 1.2"' : '';
        const strokeWCircle = isEst && !isSel ? '1.15' : '0.8';
        const labelFill = isSel ? '#9c2c18' : isCap ? '#9c2c18' : (isEst ? '#6e5c4f' : '#2b2622');
        const fontW = isSel ? '800' : (isCap || isFu ? '700' : '500');
        const strokeW = isSel ? 3.0 : 2.4;
        html += `<g class="pref-node${isSel ? ' is-selected-pref' : ''}${isEst ? ' is-estimated' : ''}" data-pref-id="${escHtml(p.id)}" transform="translate(${p._sx.toFixed(3)},${p._sy.toFixed(3)})" style="cursor:pointer">
          <g class="inv-scale">
            <circle cx="0" cy="0" r="${r}" fill="${fill}" stroke="${strokeCol}" stroke-width="${strokeWCircle}"${strokeDash}/>
            ${
              labelPos
                ? `<text x="${labelPos.dx.toFixed(1)}" y="${labelPos.dy.toFixed(1)}" text-anchor="${labelPos.anchor}" font-family="var(--serif-stack)" font-size="${fSize}" font-weight="${fontW}" fill="${labelFill}" stroke="rgba(251,248,241,0.85)" stroke-width="${strokeW}" paint-order="stroke fill">${escHtml(p.name)}</text>`
                : ''
            }
          </g>
        </g>`;
      }
      this.grpSettlements.innerHTML = html;
    }

    renderSongSettlementsLayer() {
      if (!this._songVisible() || !this.chkSongSettlements.checked) {
        this.grpSongSettlements.innerHTML = '';
        return;
      }
      const k = this.camera.k;
      const both = this.displayMode === 'compare' && this.compareFilter === 'both';
      const showAllLabels = !both || k >= 1.6;
      const items = [];
      const candidates = [];
      for (const sp of this.data.song_prefs) {
        if (!this._songPrefVisible(sp)) continue;
        const isCap = SONG_CAPITALS.has(sp.name);
        const isFu = !isCap && (SONG_FU.has(sp.name) || sp.name.endsWith('府'));
        const isSel = !!(this.selectedSongPref && (this.selectedSongPref === sp || this.selectedSongPref.name === sp.name));
        const r = isCap ? 3.6 : isFu ? 2.6 : 1.9;
        const fSize = isSel ? (isCap ? 10.6 : isFu ? 9.8 : 8.6) : (isCap ? 10.0 : isFu ? 9.2 : 8.0);
        const showLabel = showAllLabels || isCap || isFu || isSel;
        items.push({ sp, isCap, isFu, isSel, r, fSize });
        if (showLabel) {
          candidates.push({
            key: sp.name, name: sp.name, sx: sp._sx, sy: sp._sy, fSize, r,
            priority: isSel ? 0 : isCap ? 1 : isFu ? 2 : 3,
            force: isSel,
            weight: sp.total || 0,
            above: -(r + 2.4),
          });
        }
      }
      const shown = this._pickSettlementLabels(candidates, k, this._tangLabelBoxes || []);
      let html = '';
      for (const { sp, isCap, isFu, isSel, r, fSize } of items) {
        const labelPos = shown.get(sp.name);
        const fill = isSel ? '#174a75' : isCap ? '#1f496b' : '#2e5f85';
        const fontW = isSel ? '800' : (isCap || isFu ? '700' : '500');
        const strokeW = isSel ? 2.8 : 2.2;
        html += `<g class="song-pref-node${isSel ? ' is-selected-pref' : ''}" data-song-pref-id="${escHtml(sp.name)}" transform="translate(${sp._sx.toFixed(3)},${sp._sy.toFixed(3)})" style="cursor:pointer">
          <g class="inv-scale">
            <circle cx="0" cy="0" r="${r}" fill="${fill}" stroke="#fbf8f1" stroke-width="0.8"/>
            ${
              labelPos
                ? `<text x="${labelPos.dx.toFixed(1)}" y="${labelPos.dy.toFixed(1)}" text-anchor="${labelPos.anchor}" font-family="var(--serif-stack)" font-size="${fSize}" font-weight="${fontW}" fill="#1f496b" stroke="rgba(251,248,241,0.85)" stroke-width="${strokeW}" paint-order="stroke fill">${escHtml(sp.name)}</text>`
                : ''
            }
          </g>
        </g>`;
      }
      this.grpSongSettlements.innerHTML = html;
    }

    _getViewportBox(marginPx = 50) {
      const k = this.camera.k;
      const m = marginPx / k;
      return {
        minX: -this.camera.x / k - m,
        maxX: (1000 - this.camera.x) / k + m,
        minY: -this.camera.y / k - m,
        maxY: (700 - this.camera.y) / k + m,
      };
    }

    renderDynamicDetailLayers() {
      const k = this.camera.k;
      const tangVisible = this._tangDaoVisible();
      const showCounties = tangVisible && (this.chkCounties.checked || k >= 2.3 || this.selectedPref != null);
      const showLandmarks =
        tangVisible &&
        (this.chkLandmarks.checked || this.displayMode === 'landmarks' || k >= 3.2 || this.selectedPref != null);

      if (!showCounties) this.grpCounties.innerHTML = '';
      if (!showLandmarks) this.grpLandmarks.innerHTML = '';
      if (!showCounties && !showLandmarks) return;

      const vp = this._getViewportBox(60);
      const selPrefName = this.selectedPref ? this.selectedPref.name : null;
      const visualBoost = (k > 1.0 ? Math.min(1.65, Math.pow(k, 0.24)) : 1.0) * (this.fontScale || 1.0);

      // 州府ラベルと重ならないようラベル矩形を先に予約する簡易コリジョン
      const placedBoxes = [];
      const canPlaceBox = (cx, cy, halfW, halfH) => {
        const x1 = cx - halfW;
        const x2 = cx + halfW;
        const y1 = cy - halfH;
        const y2 = cy + halfH;
        for (let j = 0; j < placedBoxes.length; j++) {
          const b = placedBoxes[j];
          if (x1 < b.x2 && x2 > b.x1 && y1 < b.y2 && y2 > b.y1) return false;
        }
        placedBoxes.push({ x1, x2, y1, y2 });
        return true;
      };

      if (this.chkSettlements.checked && tangVisible) {
        for (const p of this.data.prefectures) {
          if (this.activeDaoId !== 'ALL' && p.dao_id !== this.activeDaoId) continue;
          if (p._sx < vp.minX || p._sx > vp.maxX || p._sy < vp.minY || p._sy > vp.maxY) continue;
          const scrX = p._sx * k + this.camera.x;
          const scrY = p._sy * k + this.camera.y;
          const halfW = (p.name.length * 5.2 + 4) * visualBoost;
          const halfH = 6.8 * visualBoost;
          placedBoxes.push({ x1: scrX - halfW, x2: scrX + halfW, y1: scrY - halfH * 2.1, y2: scrY + halfH * 0.5 });
        }
      }

      // 1. 管轄県
      if (showCounties) {
        let cHtml = '';
        const showCntyLabels = k >= 2.2 || selPrefName != null;
        for (let i = 0; i < this.data.counties.length; i++) {
          const c = this.data.counties[i];
          if (c._sx == null || c._sx < vp.minX || c._sx > vp.maxX || c._sy < vp.minY || c._sy > vp.maxY) continue;
          if (this.activeDaoId !== 'ALL' && c.dao_id !== this.activeDaoId) continue;
          const isSelPref = selPrefName && c.prefecture === selPrefName;
          if (selPrefName && !isSelPref && !this.chkCounties.checked && k < 2.8) continue;
          const scrX = c._sx * k + this.camera.x;
          const scrY = c._sy * k + this.camera.y;
          let drawLabel = false;
          if (showCntyLabels && (isSelPref || k >= 2.2)) {
            const halfW = (c.name.length * 4.3 + 2.5) * visualBoost;
            const halfH = 5.4 * visualBoost;
            drawLabel = canPlaceBox(scrX, scrY - 5.5 * visualBoost, halfW, halfH);
          }
          const isEstC = !!c.coord_estimated;
          const cFill = isSelPref ? (isEstC ? '#e7b5a8' : '#b5452f') : (isEstC ? '#dbe6ef' : '#2e5f85');
          const cStroke = isEstC ? (isSelPref ? '#b5452f' : '#2e5f85') : '#fff';
          const cDash = isEstC ? ' stroke-dasharray="1.4 1.0"' : '';
          cHtml += `<g class="cnty-node${isEstC ? ' is-estimated' : ''}" data-cnty-idx="${i}" transform="translate(${c._sx.toFixed(3)},${c._sy.toFixed(3)})" style="cursor:pointer">
            <g class="inv-scale">
              <circle cx="0" cy="0" r="${isSelPref ? 2.4 : 2.0}" fill="${cFill}" stroke="${cStroke}" stroke-width="${isEstC ? 0.85 : 0.6}"${cDash}/>
              ${
                drawLabel
                  ? `<text x="0" y="-3.8" text-anchor="middle" font-size="8.4" font-weight="600" fill="${isEstC ? '#4d6f8a' : '#1f496b'}" stroke="rgba(251,248,241,0.8)" stroke-width="2.0" paint-order="stroke fill">${escHtml(c.name)}</text>`
                  : ''
              }
            </g>
          </g>`;
        }
        this.grpCounties.innerHTML = cHtml;
      }

      // 2. 山川古跡（タプル展開済みオブジェクト）
      if (showLandmarks) {
        let lmHtml = '';
        const dotGrid = new Set();
        const useDotCulling = k < 6.0 && !selPrefName;
        const dotCellPx = k < 1.8 ? 11 : k < 2.8 ? 8 : 5;
        const showLmLabels = k >= 3.2 || selPrefName != null;
        for (let i = 0; i < this.data.landmarks.length; i++) {
          const lm = this.data.landmarks[i];
          if (lm._sx < vp.minX || lm._sx > vp.maxX || lm._sy < vp.minY || lm._sy > vp.maxY) continue;
          if (this.activeDaoId !== 'ALL' && lm.daoId !== this.activeDaoId) continue;
          if (this.activeLmCat !== 'ALL' && lm.c !== this.activeLmCat) continue;
          const isSelPref = selPrefName && lm.p === selPrefName;
          if (selPrefName && !isSelPref && this.displayMode !== 'landmarks' && !this.chkLandmarks.checked && k < 3.5) continue;
          const scrX = lm._sx * k + this.camera.x;
          const scrY = lm._sy * k + this.camera.y;
          if (useDotCulling && !isSelPref) {
            const dKey = Math.floor(scrX / dotCellPx) * 10000 + Math.floor(scrY / dotCellPx);
            if (dotGrid.has(dKey)) continue;
            dotGrid.add(dKey);
          }
          let drawLabel = false;
          if (showLmLabels && (isSelPref || k >= 3.2)) {
            const halfW = (lm.n.length * 4.0 + 2.0) * visualBoost;
            const halfH = 5.0 * visualBoost;
            drawLabel = canPlaceBox(scrX, scrY - 5.0 * visualBoost, halfW, halfH);
          }
          const col = LM_CAT_COLORS[lm.c] || '#5d554c';
          lmHtml += `<g class="lm-node" data-lm-idx="${lm.idx}" transform="translate(${lm._sx.toFixed(3)},${lm._sy.toFixed(3)})" style="cursor:pointer">
            <g class="inv-scale">
              <circle cx="0" cy="0" r="${selPrefName ? 2.1 : 1.75}" fill="${col}" stroke="rgba(255,255,255,0.7)" stroke-width="0.45" opacity="0.92"/>
              ${
                drawLabel
                  ? `<text x="0" y="-3.4" text-anchor="middle" font-size="8.0" fill="${col}" stroke="rgba(251,248,241,0.8)" stroke-width="1.8" paint-order="stroke fill">${escHtml(lm.n)}</text>`
                  : ''
              }
            </g>
          </g>`;
        }
        this.grpLandmarks.innerHTML = lmHtml;
      }
    }

    renderActiveRays(pref, append = false) {
      if (!pref) {
        if (!append) this.grpActiveRays.innerHTML = '';
        return;
      }
      const k = this.camera.k;
      const x1 = pref._sx;
      const y1 = pref._sy;
      let html = `<g transform="translate(${x1.toFixed(3)},${y1.toFixed(3)})" pointer-events="none"><g class="inv-scale"><circle cx="0" cy="0" r="6.5" fill="none" stroke="#b5452f" stroke-width="1.8"/><circle cx="0" cy="0" r="2.0" fill="#b5452f"/></g></g>`;

      const showRayText = k < 18.0;
      const rayOpacity = k >= 12.0 ? '0.35' : '0.88';
      const outgoing = (this.edgesBySource.get(pref.name) || []).filter((e) => e._x2 != null && e._y2 != null);

      const byTarget = new Map();
      for (const e of outgoing) {
        if (!byTarget.has(e.target)) byTarget.set(e.target, []);
        byTarget.get(e.target).push(e);
      }

      for (const [targetName, edges] of byTarget.entries()) {
        edges.sort((a, b) => (a.distance_li || 0) - (b.distance_li || 0));
        const unique = [];
        const seen = new Set();
        for (const e of edges) {
          const sig = `${e.direction}_${e.distance_li}_${e.target_detail || ''}`;
          if (!seen.has(sig)) {
            seen.add(sig);
            unique.push(e);
          }
        }
        const count = unique.length;
        unique.forEach((e, idx) => {
          const x2 = e._x2;
          const y2 = e._y2;
          const dx = x2 - x1;
          const dy = y2 - y1;
          if (idx === 0) {
            html += `<line class="net-edge-active" x1="${x1.toFixed(2)}" y1="${y1.toFixed(2)}" x2="${x2.toFixed(2)}" y2="${y2.toFixed(2)}" opacity="${rayOpacity}" marker-end="url(#arrow-vermilion)"/>`;
          }
          if (showRayText) {
            let t = k >= 5.0 ? 0.68 : 0.52;
            let textY = -2.5;
            if (count === 2) {
              t = idx === 0 ? (k >= 5.0 ? 0.42 : 0.36) : k >= 5.0 ? 0.72 : 0.66;
              textY = idx === 0 ? -4.5 : 1.0;
            } else if (count >= 3) {
              t = 0.3 + (idx * 0.42) / (count - 1);
              textY = idx % 2 === 0 ? -4.5 : 1.0;
            }
            const mx = x1 + dx * t;
            const my = y1 + dy * t;
            html += `<g transform="translate(${mx.toFixed(1)},${my.toFixed(1)})" pointer-events="none"><g class="inv-scale"><text x="0" y="${textY}" text-anchor="middle" font-size="8.8" font-weight="600" fill="#8f3524" stroke="rgba(251,248,241,0.86)" stroke-width="2.2" paint-order="stroke fill">${escHtml(targetName)} ${fmtNum(e.distance_li)}里</text></g></g>`;
          }
        });
      }
      if (append) this.grpActiveRays.insertAdjacentHTML('beforeend', html);
      else this.grpActiveRays.innerHTML = html;
    }

    renderActiveSongRays(songPref, append = false) {
      if (!songPref) return;
      const k = this.camera.k;
      const x1 = songPref._sx;
      const y1 = songPref._sy;
      let html = `<g transform="translate(${x1.toFixed(3)},${y1.toFixed(3)})" pointer-events="none"><g class="inv-scale"><circle cx="0" cy="0" r="7.6" fill="none" stroke="#2e5f85" stroke-width="1.5" stroke-dasharray="3 2"/></g></g>`;
      const outgoing = this.songEdgesBySource.get(songPref.name) || [];
      const byTarget = new Map();
      for (const e of outgoing) {
        if (!byTarget.has(e.target)) byTarget.set(e.target, []);
        byTarget.get(e.target).push(e);
      }
      let labelled = 0;
      const maxLabels = k >= 4.0 ? 14 : 8;
      for (const [targetName, edges] of byTarget.entries()) {
        edges.sort((a, b) => (a.distance_li || 0) - (b.distance_li || 0));
        const e0 = edges[0];
        html += `<line class="net-edge-active" x1="${x1.toFixed(2)}" y1="${y1.toFixed(2)}" x2="${e0._x2.toFixed(2)}" y2="${e0._y2.toFixed(2)}" stroke="#2e5f85" opacity="0.55" stroke-dasharray="4 3" stroke-width="1.4" marker-end="url(#arrow-song)"/>`;
        if (k < 18.0 && labelled < maxLabels) {
          const t = 0.56;
          const mx = x1 + (e0._x2 - x1) * t;
          const my = y1 + (e0._y2 - y1) * t;
          html += `<g transform="translate(${mx.toFixed(1)},${my.toFixed(1)})" pointer-events="none"><g class="inv-scale"><text x="0" y="0.5" text-anchor="middle" font-size="8.1" font-weight="600" fill="#1f496b" stroke="rgba(251,248,241,0.86)" stroke-width="2.0" paint-order="stroke fill">宋 ${escHtml(targetName)} ${fmtNum(e0.distance_li)}里</text></g></g>`;
          labelled++;
        }
      }
      if (append) this.grpActiveRays.insertAdjacentHTML('beforeend', html);
      else this.grpActiveRays.innerHTML = html;
    }

    // ------------------------------------------------------------------
    // 詳細カード
    // ------------------------------------------------------------------
    _hhRow(label, value, cls, maxVal) {
      const w = value && maxVal ? Math.max(1.5, Math.min(100, (value / maxVal) * 100)) : 0;
      return `<div style="display:flex;align-items:center;gap:6px;margin:3px 0;font-size:11.5px;">
        <span style="width:50px;flex:none;color:var(--text-secondary);">${label}</span>
        <div style="flex:1;height:9px;border-radius:4px;background:#e7ded0;overflow:hidden;"><div class="${cls}" style="height:100%;width:${w.toFixed(1)}%;"></div></div>
        <span style="width:72px;text-align:right;font-weight:600;font-variant-numeric:tabular-nums;">${value ? fmtNum(value) : '—'}</span>
      </div>`;
    }

    _songDetailBlock(pref) {
      const song = pref.song;
      if (!song) {
        return `<div class="hh-bar-wrap"><div style="font-size:11.5px;line-height:1.65;color:var(--text-secondary);">『太平寰宇記』に同名で対応する州府が見つかりません（参照側の座標データ欠落・同名異地・改称・軍監昇格などの可能性）。宋側の比較は保留しています。</div></div>`;
      }
      const zhu = song.zhu || 0;
      const ke = song.ke || 0;
      const tot = song.total || 0;
      const hasBreak = zhu + ke > 0 && tot > 0;
      const zhuPct = hasBreak ? Math.round((zhu / tot) * 100) : 0;
      const kePct = hasBreak ? 100 - zhuPct : 0;
      const maxHH = Math.max(pref.kaiyuan_hu || 0, pref.yuanhe_hu || 0, tot);
      const vsKai = pctChange(tot, pref.kaiyuan_hu);
      const vsYuan = pctChange(tot, pref.yuanhe_hu);
      const songTangDaoId = (this.data.song_to_tang_dao || {})[song.dao_id];
      const daoChanged = songTangDaoId && songTangDaoId !== pref.dao_id;
      const tangDaoObj = daoChanged ? this.daoById.get(songTangDaoId) : null;
      let html = `<div class="hh-bar-wrap">
        <div style="display:flex;justify-content:space-between;gap:6px;flex-wrap:wrap;align-items:baseline;">
          <strong style="color:#1f496b;font-size:12px;">北宋・${escHtml(song.dao)}『太平寰宇記』「${escHtml(song.name)}」</strong>
          <span style="font-size:10.5px;color:var(--text-muted);">${escHtml(song.vol || '')}${song.jun_name ? ' · ' + escHtml(song.jun_name) : ''}</span>
        </div>
        <div style="margin:5px 0 3px;">${this._hhRow('宋皇朝戸', tot, 'hh-bar-yuanhe', maxHH)}</div>
        ${
          hasBreak
            ? `<div class="hh-bar-track"><div class="hh-bar-zhu" style="width:${zhuPct}%" title="主戸 ${fmtNum(zhu)}"></div><div class="hh-bar-ke" style="width:${kePct}%" title="客戸 ${fmtNum(ke)}"></div></div>
               <div style="display:flex;justify-content:space-between;font-size:10.5px;color:var(--text-secondary);gap:6px;flex-wrap:wrap;">
                 <span style="color:#b5452f;">■ 主戸: ${fmtOrDash(zhu)} (${zhuPct}%)</span>
                 <span style="color:#b86b1e;">■ 客戸: ${fmtOrDash(ke)} (${kePct}%)</span>
               </div>`
            : `<div style="font-size:10.5px;color:var(--text-muted);">主戸・客戸の内訳は記載なし（合計 ${fmtOrDash(tot)} 戸）</div>`
        }
        <div style="font-size:11.5px;margin-top:6px;line-height:1.7;color:var(--text-main);">
          宋治所: <strong>${escHtml(song.seat || '記載なし')}</strong>${song.county_count != null ? ` ／ 管轄県: ${song.county_count}県` : ''}<br/>
          宋書所引の唐戸数: <strong>${fmtOrDash(song.tang)}</strong> 戸（唐・開元戸 ${fmtOrDash(pref.kaiyuan_hu)} 戸）
        </div>
        <div style="font-size:11px;color:var(--text-secondary);margin-top:5px;line-height:1.6;">
          宋皇朝戸 vs 唐開元戸: <strong style="color:${vsKai != null && vsKai < 0 ? '#b5452f' : '#2e7357'}">${fmtPct(vsKai)}</strong>
          　／　vs 唐元和戸: <strong style="color:${vsYuan != null && vsYuan < 0 ? '#b5452f' : '#2e7357'}">${fmtPct(vsYuan)}</strong>
        </div>
        ${
          daoChanged
            ? `<div style="font-size:11px;color:#8f3524;margin-top:6px;line-height:1.55;background:rgba(181,69,47,0.08);border:1px solid rgba(181,69,47,0.22);border-radius:6px;padding:5px 7px;">⚠ 唐宋道境の変更: 唐・${escHtml(pref.dao)} → 北宋・${escHtml(song.dao)}（宋道は唐・${escHtml(tangDaoObj ? tangDaoObj.name : '')}に対応）</div>`
            : ''
        }
      </div>`;
      return html;
    }

    _introBlockHtml(title, introZh, introJa, isPref = false) {
      const zh = (introZh || '').trim();
      const ja = (introJa || '').trim();
      const boxCls = isPref ? 'intro-box is-pref' : 'intro-box';
      if (!zh && !ja) {
        return `<div class="section-subhead"><span>${escHtml(title)}</span></div><div class="${boxCls}"><span style="color:var(--text-muted);">沿革未収録（底本に個別記事なし・欠損、または複数県一括記載／古跡記事へ統合）</span></div>`;
      }
      const heading = ja ? `${title}（現代語訳）` : `${title}（原典）`;
      let html = `<div class="section-subhead"><span>${escHtml(heading)}</span></div><div class="${boxCls}">`;
      html += `<div class="intro-modern">${escHtml(ja || zh)}</div>`;
      if (ja && zh) {
        html += `<details class="intro-original"><summary>漢文原文を表示</summary><div class="intro-original-text">${escHtml(zh)}</div></details>`;
      }
      html += `</div>`;
      return html;
    }

    _prefDetailHtml(pref) {
      const p = pref;
      const song = p.song;
      let html = '';

      // 1. 所属・分類タグ
      html += `<div class="tag-cloud" style="margin-bottom:6px;">
        <button type="button" class="info-tag" data-act="dao" data-dao-id="${escHtml(p.dao_id)}" title="唐十道の詳細を見る">唐・${escHtml(p.dao)}（${escHtml(p.vol)}）</button>
        ${p.zhen_id ? `<button type="button" class="info-tag" data-act="zhen" data-zhen-id="${escHtml(p.zhen_id)}" title="節度使・觀察使の詳細を見る">${escHtml(p.zhen || '所属鎮')}</button>` : ''}
        ${song ? `<button type="button" class="info-tag cit-tag" data-act="song-pref" data-song-pref-name="${escHtml(song.name)}" title="北宋『太平寰宇記』側の州府">宋・${escHtml(song.dao)} / ${escHtml(song.name)}（${escHtml(song.vol || '')}）</button>` : `<span class="info-tag cit-tag">宋『太平寰宇記』突合なし</span>`}
      </div>`;

      // 2. 戸口
      const maxHH = Math.max(p.kaiyuan_hu || 0, p.yuanhe_hu || 0, song ? song.total || 0 : 0);
      const change = pctChange(p.yuanhe_hu, p.kaiyuan_hu);
      html += `<div class="section-subhead"><span>戸口の変遷（開元 → 元和 → 北宋）</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">単位: 戸</span></div>`;
      html += `<div class="hh-bar-wrap">
        <div style="font-size:11px;color:var(--text-secondary);margin-bottom:3px;">『元和郡県図志』記載の唐戸（同一縮尺）</div>
        ${this._hhRow('開元戸', p.kaiyuan_hu, 'hh-bar-ke', maxHH)}
        ${this._hhRow('元和戸', p.yuanhe_hu, 'hh-bar-zhu', maxHH)}
        <div style="font-size:11px;color:var(--text-secondary);margin-top:4px;line-height:1.6;">
          元和／開元: <strong style="color:${change != null && change < 0 ? '#b5452f' : '#2e7357'}">${fmtPct(change)}</strong>
          ${p.kaiyuan_xiang != null || p.yuanhe_xiang != null ? ` ／ 郷数: 開元 ${p.kaiyuan_xiang != null ? p.kaiyuan_xiang : '—'} → 元和 ${p.yuanhe_xiang != null ? p.yuanhe_xiang : '—'}` : ''}
        </div>
      </div>`;
      html += this._songDetailBlock(p);

      // 3. 州境・八到
      html += `<div class="section-subhead"><span>州境・八到（四至里程）</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">${p.badao ? p.badao.length : 0}件</span></div>`;
      html += `<div style="font-size:11.5px;color:var(--text-secondary);margin-bottom:4px;">州境: 東西 ${p.east_west_li != null ? fmtNum(p.east_west_li) + '里' : '記載なし'} ／ 南北 ${p.north_south_li != null ? fmtNum(p.north_south_li) + '里' : '記載なし'}</div>`;
      if (p.badao && p.badao.length) {
        const edgeList = this.edgesBySource.get(p.name) || [];
        html += `<div class="genealogy-list">`;
        p.badao.forEach((b, bi) => {
          const edgeObj = edgeList[bi] || null;
          const et = edgeObj && edgeObj.edge_type ? edgeObj.edge_type : '';
          const unresBadge = edgeObj && !edgeObj.resolved
            ? `<span style="font-size:9.5px;color:#8a5a1f;background:rgba(217,138,60,0.16);border:1px solid rgba(217,138,60,0.4);border-radius:4px;padding:0 4px;margin-left:4px;white-space:nowrap;">未解決</span>`
            : '';
          const typeBadge = et
            ? `<span style="font-size:9.5px;color:var(--text-muted);background:rgba(43,38,34,0.06);border-radius:4px;padding:0 4px;margin-left:4px;white-space:nowrap;">${escHtml(et)}</span>`
            : '';
          html += `<div class="sizhi-row" style="cursor:default;"><span>${escHtml(b.raw || `${b.direction || ''}至${b.target || ''}${b.distance_li != null ? b.distance_li + '里' : ''}`)}${typeBadge}${unresBadge}</span><span style="font-size:10.5px;color:var(--text-muted);font-variant-numeric:tabular-nums;flex:none;">${b.distance_li != null ? fmtNum(b.distance_li) + '里' : ''}</span></div>`;
        });
        html += `</div>`;
      } else {
        html += `<div style="font-size:11.5px;color:var(--text-muted);">八到里程の記載は抽出されていません。</div>`;
      }

      // 4. 管轄県
      const counties = this.countiesByPref.get(p.name) || [];
      const listedNames = p.county_names || [];
      html += `<div class="section-subhead"><span>管轄県</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">配置済 ${counties.length}県${listedNames.length !== counties.length ? ` ／ 本文延べ ${listedNames.length}県` : ''}</span></div>`;
      if (counties.length) {
        html += `<div class="tag-cloud">`;
        for (const c of counties) {
          html += `<button type="button" class="info-tag county-tag" data-act="county" data-cnty-idx="${c._idx}" style="font-family:inherit;">${escHtml(c.name)}${c.coord_estimated ? ' ※' : ''}</button>`;
        }
        html += `</div>`;
        if (counties.some((c) => c.coord_estimated)) {
          html += `<div style="font-size:10px;color:var(--text-muted);margin-top:2px;">※は州治周辺の推定配置</div>`;
        }
      } else if (listedNames.length) {
        html += `<div style="font-size:11px;color:var(--text-secondary);margin-bottom:4px;">個別県条欠落／集合見出しのため点配置なし（本文記載の延べ ${listedNames.length} 県を参考表示）</div><div class="tag-cloud">`;
        for (const cn of listedNames) {
          html += `<span class="info-tag county-tag" style="cursor:default;opacity:0.78;">${escHtml(cn)}</span>`;
        }
        html += `</div>`;
      } else {
        html += `<div style="font-size:11.5px;color:var(--text-muted);">管轄県の記載は抽出されていません。</div>`;
      }

      // 5. 山川古跡
      const lms = this.landmarksByPref.get(p.name) || [];
      if (lms.length) {
        const shown = lms.slice(0, 36);
        html += `<div class="section-subhead"><span>山川・古跡（NER抽出）</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">${lms.length}件</span></div>`;
        html += `<div class="tag-cloud">`;
        for (const lm of shown) {
          html += `<button type="button" class="info-tag" data-act="lm" data-lm-idx="${lm.idx}" style="font-family:inherit;"><span style="color:${LM_CAT_COLORS[lm.c] || '#5d554c'};">●</span> ${escHtml(lm.n)}<span style="opacity:0.62;font-size:10px;">（${escHtml(lm.c)}）</span></button>`;
        }
        html += `</div>`;
        if (lms.length > shown.length) {
          html += `<div style="font-size:10.5px;color:var(--text-muted);margin-top:2px;">ほか ${lms.length - shown.length} 件（地図の拡大表示または検索から参照）</div>`;
        }
      }

      // 6. 貢賦
      if (p.gongfu) {
        html += `<div class="section-subhead"><span>貢賦</span></div><div style="font-size:11.5px;line-height:1.65;background:rgba(255,255,255,0.55);border:1px solid rgba(43,38,34,0.1);border-radius:8px;padding:7px 9px;white-space:pre-wrap;">${escHtml(p.gongfu)}</div>`;
      }

      // 7. 沿革（現代語訳＋折りたたみ漢文原文）
      if (p.intro || p.intro_ja) {
        html += this._introBlockHtml('州府沿革', p.intro, p.intro_ja, true);
      }

      return html;
    }

    openPrefectureDetail(pref, fly = true) {
      if (!pref) return;
      this._clearSelection();
      this.selectedPref = pref;
      this._openCardType = 'pref';
      this.genCard.classList.remove('is-hidden');
      this.genKicker.textContent = `唐・${pref.dao} · ${pref.vol} · 州府考証`;
      this.genHeading.textContent = pref.name;
      this.genSub.textContent = `治所: ${pref.seat || '記載なし（本文欠落等）'} ｜ 州境: 東西${pref.east_west_li != null ? pref.east_west_li + '里' : '—'}・南北${pref.north_south_li != null ? pref.north_south_li + '里' : '—'} ｜ 座標: [${pref.coord[0]}, ${pref.coord[1]}]（${pref.coord_source || '推定'}${pref.coord_estimated ? '［推定配置］' : ''}）`;
      if (fly) {
        this.flyToGeo(pref.coord[0], pref.coord[1], Math.max(this.camera.k, 5.2));
      }
      this.renderPrefectures();
      this.renderSongPrefs();
      this.renderSettlementsLayer();
      this.renderDynamicDetailLayers();
      this._refreshActiveRays();
      this.updateSidePane();
      this.genBody.innerHTML = this._prefDetailHtml(pref);
      this.genBody.scrollTop = 0;
    }

    openCountyDetail(county, fly = true) {
      if (!county) return;
      this._clearSelection();
      this.selectedCounty = county;
      this._openCardType = 'county';
      this.genCard.classList.remove('is-hidden');
      this.genKicker.textContent = `唐・${county.dao} · ${county.prefecture} · ${county.vol} · 管轄県考証`;
      this.genHeading.textContent = county.name;
      const pos = county.direction ? `州の${county.direction}${county.distance_li != null ? county.distance_li + '里' : ''}` : '州郭下または州域内';
      this.genSub.textContent = `所属: ${county.prefecture} ｜ 等級: ${county.rank || '記載なし'} ｜ 州治からの位置: ${pos} ｜ 座標: [${county.coord[0]}, ${county.coord[1]}]（${county.coord_source || '推定'}${county.coord_estimated ? '［推定配置］' : ''}）`;
      if (fly) {
        this.flyToGeo(county.coord[0], county.coord[1], Math.max(this.camera.k, 9.0));
      }
      this.renderPrefectures();
      this.renderSongPrefs();
      this.renderDynamicDetailLayers();
      this._refreshActiveRays();
      this.updateSidePane();

      const parentPref = this.prefByName.get(county.prefecture);
      const lms = this.landmarksByCounty.get(`${county.prefecture}|${county.name}`) || [];
      let html = `<div class="tag-cloud" style="margin-bottom:6px;">`;
      if (parentPref && parentPref.id) {
        html += `<button type="button" class="info-tag" data-act="pref" data-pref-id="${escHtml(parentPref.id)}">← ${escHtml(parentPref.name)}の州府詳細へ</button>`;
      }
      html += `<button type="button" class="info-tag" data-act="dao" data-dao-id="${escHtml(county.dao_id)}">${escHtml(county.dao)}</button></div>`;

      html += this._introBlockHtml('県建置沿革', county.intro, county.intro_ja, false);

      html += `<div class="section-subhead"><span>${escHtml(county.name)}内の山川・古跡</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">${lms.length}件</span></div>`;
      if (lms.length) {
        for (const lm of lms) {
          const col = LM_CAT_COLORS[lm.c] || '#5d554c';
          html += `<div class="sizhi-row" data-act="lm" data-lm-idx="${lm.idx}" style="display:block;cursor:pointer;">
            <div style="font-size:12px;font-weight:600;"><span style="color:${col};">●</span> 【${escHtml(lm.c)}】${escHtml(lm.n)}
              <span style="font-weight:400;color:var(--vermilion);font-size:11px;">${lm.dir ? `県の${escHtml(lm.dir)}${lm.li != null ? fmtNum(lm.li) + '里' : ''}` : ''}</span>
            </div>
            <div style="font-size:11px;color:var(--text-secondary);line-height:1.55;margin-top:2px;">${escHtml(((lm.desc_ja || lm.desc) || '').slice(0, 110))}${((lm.desc_ja || lm.desc) || '').length > 110 ? '…' : ''}</div>
          </div>`;
        }
      } else {
        html += `<div style="font-size:11.5px;color:var(--text-muted);">この県に紐づく山川古跡は抽出されていません。</div>`;
      }
      this.genBody.innerHTML = html;
      this.genBody.scrollTop = 0;
    }

    openLandmarkDetail(lm, fly = true) {
      if (!lm) return;
      this._clearSelection();
      this.selectedLandmark = lm;
      this._openCardType = 'lm';
      this.genCard.classList.remove('is-hidden');
      this.genKicker.textContent = `${lm.dao || ''} · ${lm.vol || ''} · 【${lm.c}】考証`;
      this.genHeading.textContent = lm.n;
      this.genSub.textContent = `所在: ${lm.p} ${lm.cnty} ｜ 位置: ${lm.dir ? `${lm.dir}へ` : ''}${lm.li != null ? fmtNum(lm.li) + '里' : '距離記載なし'} ｜ 推定座標: [${Number(lm.lon).toFixed(2)}, ${Number(lm.lat).toFixed(2)}]`;
      if (fly) {
        this.flyToGeo(lm.lon, lm.lat, Math.max(this.camera.k, 12.0));
      }
      this.renderPrefectures();
      this.renderSongPrefs();
      this.renderDynamicDetailLayers();
      this._refreshActiveRays();
      this.updateSidePane();

      const parentPref = this.prefByName.get(lm.p);
      const county = (this.data.counties || []).find((c) => c.prefecture === lm.p && c.name === lm.cnty);
      const col = LM_CAT_COLORS[lm.c] || '#5d554c';
      let html = `<div class="tag-cloud" style="margin-bottom:6px;">
        <span class="info-tag" style="background:${col};color:#fff;border-color:${col};cursor:default;">${escHtml(lm.c)}</span>
        ${county ? `<button type="button" class="info-tag county-tag" data-act="county" data-cnty-idx="${county._idx}" style="font-family:inherit;">${escHtml(lm.cnty)}の県詳細</button>` : ''}
        ${parentPref ? `<button type="button" class="info-tag" data-act="pref" data-pref-id="${escHtml(parentPref.id)}">${escHtml(lm.p)}の州府詳細</button>` : ''}
      </div>`;
      const lmZh = (lm.desc || '').trim();
      const lmJa = (lm.desc_ja || '').trim();
      const lmHasJa = !!lmJa && lmJa !== lmZh;
      if (!lmZh && !lmJa) {
        html += `<div class="intro-box is-landmark"><span style="color:var(--text-muted);">解説本文の抽出なし</span></div>`;
      } else {
        html += `<div class="section-subhead"><span>${lmHasJa ? '解説（現代語訳）' : '解説（原典）'}</span></div>`;
        html += `<div class="intro-box is-landmark"><div class="intro-modern">${escHtml(lmHasJa ? lmJa : lmZh)}</div>`;
        if (lmHasJa) {
          html += `<details class="intro-original"><summary>漢文原文を表示</summary><div class="intro-original-text">${escHtml(lmZh)}</div></details>`;
        }
        html += `</div>`;
      }
      html += `<div style="font-size:10.5px;color:var(--text-muted);line-height:1.6;margin-top:8px;">座標は『元和郡県図志』の距離・方位記事と州治／県治の座標から推定した参考値です。現代の地形図上の正確な遺跡位置を示すものではありません。</div>`;
      this.genBody.innerHTML = html;
      this.genBody.scrollTop = 0;
    }

    openZhenDetail(zhen, fly = true) {
      if (!zhen) return;
      this._clearSelection();
      this.selectedZhen = zhen;
      this._openCardType = 'zhen';
      this.genCard.classList.remove('is-hidden');
      const daoNames = (zhen.dao_ids || []).map((id) => (this.daoById.get(id) || {}).name || id).join('・');
      this.genKicker.textContent = `唐・節度使／觀察使 · ${zhen.type}`;
      this.genHeading.textContent = zhen.name;
      this.genSub.textContent = `管轄道: ${daoNames || '—'} ｜ 管轄州府: ${(zhen.states || []).length} ｜ 中心座標: [${zhen.anchor[0]}, ${zhen.anchor[1]}]`;
      if (fly && zhen.anchor) {
        this.flyToGeo(zhen.anchor[0], zhen.anchor[1], Math.max(this.camera.k, 2.5));
      }
      this.renderPrefectures();
      this.renderSongPrefs();
      this.renderDynamicDetailLayers();
      this._refreshActiveRays();
      this.updateSidePane();

      let html = `<div class="stat-grid-box">
        <div class="stat-card"><div class="stat-lbl">開元戸</div><div class="stat-val">${fmtOrDash(zhen.kaiyuan_hu)}</div><div class="stat-sub">『元和郡県図志』</div></div>
        <div class="stat-card"><div class="stat-lbl">元和戸</div><div class="stat-val">${fmtOrDash(zhen.yuanhe_hu)}</div><div class="stat-sub">減少率 ${fmtPct(pctChange(zhen.yuanhe_hu, zhen.kaiyuan_hu))}</div></div>
        <div class="stat-card"><div class="stat-lbl">宋皇朝戸（突合分）</div><div class="stat-val">${fmtOrDash(zhen.song_hu)}</div><div class="stat-sub">対応宋州府 ${zhen.matched_song_count || 0}／${(zhen.states || []).length}</div></div>
        <div class="stat-card"><div class="stat-lbl">管轄州府</div><div class="stat-val">${(zhen.states || []).length} 州府</div><div class="stat-sub">${escHtml(zhen.type)}</div></div>
      </div>`;
      html += `<div style="font-size:12.5px;line-height:1.75;background:rgba(255,255,255,0.62);padding:9px 11px;border-radius:8px;border-left:3px solid var(--vermilion);">${escHtml(zhen.desc || '')}</div>`;
      html += `<div class="section-subhead"><span>管轄州府</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">${(zhen.states || []).length}件</span></div><div class="tag-cloud">`;
      for (const st of zhen.states || []) {
        const p = this.prefByName.get(st);
        if (p && p.id) {
          html += `<button type="button" class="info-tag" data-act="pref" data-pref-id="${escHtml(p.id)}" style="font-family:inherit;">${escHtml(st)}</button>`;
        } else {
          html += `<span class="info-tag" style="cursor:default;">${escHtml(st)}</span>`;
        }
      }
      html += `</div>`;
      this.genBody.innerHTML = html;
      this.genBody.scrollTop = 0;
    }

    openSongPrefDetail(sp, fly = true) {
      if (!sp) return;
      const tangPref = this.songToTang.get(sp.name);
      if (tangPref) {
        this.openPrefectureDetail(tangPref, fly);
        return;
      }
      this._clearSelection();
      this.selectedSongPref = sp;
      this._openCardType = 'song-pref';
      this.genCard.classList.remove('is-hidden');
      this.genKicker.textContent = `北宋・太平寰宇記 · ${sp.dao} · ${sp.vol} · 州府考証`;
      this.genHeading.textContent = `宋・${sp.name}`;
      this.genSub.textContent = `宋治所: ${sp.seat || '記載なし'} ｜ 宋属道: ${sp.dao} ｜ 座標: [${sp.coord[0]}, ${sp.coord[1]}]`;
      if (fly) {
        this.flyToGeo(sp.coord[0], sp.coord[1], Math.max(this.camera.k, 5.2));
      }
      this.renderPrefectures();
      this.renderSongPrefs();
      this.renderSongSettlementsLayer();
      this.renderDynamicDetailLayers();
      this._refreshActiveRays();
      this.updateSidePane();

      const zhu = sp.zhu || 0;
      const ke = sp.ke || 0;
      const tot = sp.total || 0;
      const hasBreak = zhu + ke > 0 && tot > 0;
      const zhuPct = hasBreak ? Math.round((zhu / tot) * 100) : 0;
      const kePct = hasBreak ? 100 - zhuPct : 0;
      let html = `<div class="tag-cloud" style="margin-bottom:6px;">
        <button type="button" class="info-tag cit-tag" data-act="song-dao" data-song-dao-id="${escHtml(sp.dao_id)}">宋・${escHtml(sp.dao)}</button>
        ${sp.jun_name ? `<span class="info-tag cit-tag" style="cursor:default;">${escHtml(sp.jun_name)}</span>` : ''}
      </div>`;
      html += `<div class="hh-bar-wrap">
        <div style="font-size:11.5px;display:flex;justify-content:space-between;gap:6px;flex-wrap:wrap;">
          <span><strong>皇朝戸:</strong> ${sp.total != null ? fmtHouseholds(sp.total) : '記載なし'}</span>
          <span style="color:var(--text-secondary);">唐所引戸数: ${fmtOrDash(sp.tang)}</span>
        </div>
        ${
          hasBreak
            ? `<div class="hh-bar-track"><div class="hh-bar-zhu" style="width:${zhuPct}%"></div><div class="hh-bar-ke" style="width:${kePct}%"></div></div>
               <div style="display:flex;justify-content:space-between;font-size:10.5px;color:var(--text-secondary);">
                 <span style="color:#b5452f;">■ 主戸: ${fmtNum(zhu)} (${zhuPct}%)</span>
                 <span style="color:#b86b1e;">■ 客戸: ${fmtNum(ke)} (${kePct}%)</span>
               </div>`
            : `<div style="font-size:10.5px;color:var(--text-muted);margin-top:4px;">主戸・客戸の内訳は欠損または記載なし</div>`
        }
        <div style="font-size:11.5px;margin-top:6px;color:var(--text-secondary);line-height:1.65;">
          ${sp.county_count != null ? `宋管轄県: ${sp.county_count}県` : ''}${sp.jun_name ? ` ／ 郡名: ${escHtml(sp.jun_name)}` : ''}
        </div>
      </div>`;
      html += `<div class="hh-bar-wrap"><div style="font-size:11.5px;line-height:1.65;color:var(--text-secondary);">この州府は『元和郡県図志』（唐・元和八年）に同名で対応する州府が見つかりません（唐側の欠巻・改名・同名異地など）。唐側の戸口・八到は唐データ側の該当州府を参照してください。</div></div>`;

      const outEdges = this.songEdgesBySource.get(sp.name) || [];
      html += `<div class="section-subhead"><span>宋『四至八到』里程</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">${outEdges.length}件</span></div>`;
      if (outEdges.length) {
        html += `<div class="genealogy-list">`;
        for (const e of outEdges) {
          html += `<div class="sizhi-row" style="cursor:default;"><span>${escHtml(e.direction || '')}至 ${escHtml(e.target)}</span><span style="font-size:10.5px;color:var(--text-muted);font-variant-numeric:tabular-nums;flex:none;">${e.distance_li != null ? fmtNum(e.distance_li) + '里' : '—'}</span></div>`;
        }
        html += `</div>`;
      }
      this.genBody.innerHTML = html;
      this.genBody.scrollTop = 0;
    }

    openSongDaoDetail(sd, fly = true) {
      if (!sd) return;
      this._clearSelection();
      this.selectedSongDao = sd;
      this._openCardType = 'song-dao';
      const tangDaoId = sd.tang_dao_id || (this.data.song_to_tang_dao || {})[sd.id];
      const tangDao = this.daoById.get(tangDaoId);
      this.genCard.classList.remove('is-hidden');
      this.genKicker.textContent = `北宋・太平寰宇記 · 宋初十三道 · ${sd.name}`;
      this.genHeading.textContent = `宋・${sd.name}`;
      this.genSub.textContent = `収録巻: ${sd.vols} ｜ 京師・首府: ${sd.capital} ｜ 対応する唐道: ${tangDao ? '唐・' + tangDao.name : '—'}`;
      if (fly && sd.anchor) {
        this.flyToGeo(sd.anchor[0], sd.anchor[1], Math.max(this.camera.k, 2.0));
      }
      this.renderPrefectures();
      this.renderSongPrefs();
      this.renderDynamicDetailLayers();
      this._refreshActiveRays();
      this.updateSidePane();

      let html = `<div class="tag-cloud" style="margin-bottom:6px;">`;
      if (tangDao) {
        html += `<button type="button" class="info-tag" data-act="dao" data-dao-id="${escHtml(tangDao.id)}">対応する唐道: ${escHtml(tangDao.name)}</button>`;
      }
      html += `</div>`;
      const sdNoBreakGap = (sd.song_total_households || 0) - (sd.song_zhu_households || 0) - (sd.song_ke_households || 0);
      const sdBreakNote = sdNoBreakGap > 0
        ? `<div class="stat-note" title="内訳記載のない宋州府（合計${fmtNum(sdNoBreakGap)}戸）は主戸・客戸に不算入です。" style="font-size:10px;color:var(--text-muted);margin-top:3px;line-height:1.45;cursor:help;">※内訳記載のない州府（${fmtNum(sdNoBreakGap)}戸）は主客内訳に不算入</div>`
        : '';
      html += `<div class="stat-grid-box">
        <div class="stat-card"><div class="stat-lbl">宋州府数</div><div class="stat-val">${sd.prefecture_count} 州府</div><div class="stat-sub">${escHtml(sd.vols)}</div></div>
        <div class="stat-card"${sdBreakNote ? ` title="主戸・客戸の内訳記載がない宋州府（合計${fmtNum(sdNoBreakGap)}戸）は主客内訳に不算入"` : ''}><div class="stat-lbl">宋皇朝戸</div><div class="stat-val">${fmtOrDash(sd.song_total_households)}</div><div class="stat-sub">主戸 ${fmtOrDash(sd.song_zhu_households)} ／ 客戸 ${fmtOrDash(sd.song_ke_households)}</div>${sdBreakNote}</div>
        <div class="stat-card"><div class="stat-lbl">唐・開元戸（宋書所引）</div><div class="stat-val">${fmtOrDash(sd.tang_households)}</div><div class="stat-sub">『太平寰宇記』引唐戸</div></div>
        <div class="stat-card"><div class="stat-lbl">唐・元和戸</div><div class="stat-val">${tangDao ? fmtOrDash(tangDao.yuanhe_hu) : '—'}</div><div class="stat-sub">${tangDao ? escHtml(tangDao.name) : ''}</div></div>
      </div>`;
      html += `<div style="font-size:12.5px;line-height:1.75;background:rgba(255,255,255,0.62);padding:9px 11px;border-radius:8px;border-left:3px solid #2e5f85;">${escHtml(sd.desc || '')}</div>`;
      const prefs = this.songPrefsByDao.get(sd.id) || [];
      html += `<div class="section-subhead"><span>収録宋州府</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">${prefs.length}件</span></div><div class="tag-cloud">`;
      for (const sp of prefs) {
        html += `<button type="button" class="info-tag county-tag" data-act="song-pref" data-song-pref-name="${escHtml(sp.name)}" style="font-family:inherit;">${escHtml(sp.name)}</button>`;
      }
      html += `</div>`;
      this.genBody.innerHTML = html;
      this.genBody.scrollTop = 0;
    }

    // ------------------------------------------------------------------
    // サイドパネル（十道総覧・道別詳細）
    // ------------------------------------------------------------------
    _prefListHtml(prefs) {
      let html = '';
      for (const p of prefs) {
        const isSel = this.selectedPref && this.selectedPref.id === p.id;
        const change = pctChange(p.yuanhe_hu, p.kaiyuan_hu);
        html += `<div class="pref-list-item${isSel ? ' is-selected' : ''}" data-pref-id="${escHtml(p.id)}">
          <div style="min-width:0;">
            <strong>${escHtml(p.name)}</strong>
            <span style="font-size:10.5px;color:var(--text-muted);"> ${p.zhen ? escHtml(p.zhen) + ' · ' : ''}${escHtml(p.vol)}</span>
          </div>
          <div style="font-size:10.5px;color:var(--text-secondary);text-align:right;line-height:1.45;flex:none;">
            ${p.county_names.length}県${p.badao && p.badao.length ? '・八到' + p.badao.length : ''}<br/>
            開元 ${fmtOrDash(p.kaiyuan_hu)} → 元和 ${fmtOrDash(p.yuanhe_hu)}${change != null ? ` <span style="color:var(--vermilion)">(${fmtPct(change, 0)})</span>` : ''}
          </div>
        </div>`;
      }
      return html;
    }

    updateSidePane() {
      const titleEl = document.getElementById('dynasty-title');
      const spanEl = document.getElementById('dynasty-span');
      const seatEl = document.getElementById('dynasty-seat');
      const descEl = document.getElementById('dynasty-summary');
      const statsEl = document.getElementById('dao-stats-container');
      const listEl = document.getElementById('prefecture-list-container');
      const headingEl = document.getElementById('txt-milestones-heading');
      const meta = this.data.meta || {};
      const isAll = this.activeDaoId === 'ALL';
      const daoObj = isAll ? null : this.daoById.get(this.activeDaoId);

      let statsHtml = '';
      let listHtml = '';

      if (isAll) {
        titleEl.textContent = '唐十道・節度使觀察使総覧';
        spanEl.textContent = '元和八年（813）・現存三十四巻';
        seatEl.textContent = '上都京兆府（長安） · 東都河南府（洛陽） · 北都太原府';
        descEl.textContent =
          `唐・李吉甫撰『元和郡県図志』は元和八年（813）に撰進された全四十巻の全国地理総志（現存三十四巻・欠巻六巻：卷19・20・23・24・35・36）。関内・河南・河東・河北・山南・淮南（卷24全闕）・江南・劍南・嶺南・隴右の十道のもと、四十三鎮、二百五十七州府、配置済み一千二百八十八県（本文延べ一千三百九県）を収録し、州境・八到里程・開元戸と元和戸・貢賦・山川古跡を記す。北宋『太平寰宇記』（${meta.song_data_version || '最新版'}）と重ね、唐宋の政区・戸口・距離感の変遷を読む。`;

        const resolved = this.data.edges.filter((e) => e._x1 != null && e.tortuosity != null);
        const avgT = resolved.length ? resolved.reduce((s, e) => s + e.tortuosity, 0) / resolved.length : null;
        const songNoBreakPrefs = this.data.prefectures.filter((p) => {
          if (!p.song) return false;
          const tot = p.song.total || 0;
          const brk = (p.song.zhu || 0) + (p.song.ke || 0);
          return tot > 0 && brk === 0;
        });
        const songNoBreakTotal = songNoBreakPrefs.reduce((s, p) => s + (p.song.total || 0), 0);
        const songBreakNote = songNoBreakPrefs.length
          ? `<div class="stat-note" title="『太平寰宇記』に主戸・客戸の内訳記載がない${songNoBreakPrefs.length}州府（合計${fmtNum(songNoBreakTotal)}戸）は主戸・客戸の集計対象外です。そのため皇朝戸総計（${fmtNum(meta.song_matched_total)}戸）と主戸＋客戸（${fmtNum((meta.song_matched_zhu || 0) + (meta.song_matched_ke || 0))}戸）は一致しません。" style="font-size:10px;color:var(--text-muted);margin-top:3px;line-height:1.45;cursor:help;">※主客内訳の記載がない${songNoBreakPrefs.length}州府（${fmtNum(songNoBreakTotal)}戸）は内訳に不算入</div>`
          : '';
        statsHtml += `<div class="stat-grid-box">
          <div class="stat-card"><div class="stat-lbl">唐・州府 / 管轄県</div><div class="stat-val">${meta.prefecture_count} 州府 / ${fmtNum(meta.county_count)} 県</div><div class="stat-sub">本文延べ ${fmtNum(meta.listed_county_count || meta.county_count)} 県（差${meta.unmapped_county_diff || 0}）・${meta.zhen_count}鎮</div></div>
          <div class="stat-card"><div class="stat-lbl">開元戸 → 元和戸</div><div class="stat-val">${fmtNum(meta.kaiyuan_total)} → ${fmtNum(meta.yuanhe_total)}</div><div class="stat-sub">記載州府計（開元欠測${meta.kaiyuan_missing_count || 0}・元和欠測${meta.yuanhe_missing_count || 0}）</div></div>
          <div class="stat-card" title="主戸・客戸の内訳記載がない${songNoBreakPrefs.length}州府（${fmtNum(songNoBreakTotal)}戸）は主客内訳に不算入"><div class="stat-lbl">宋突合 ${meta.matched_song_count}州府 皇朝戸</div><div class="stat-val">${fmtNum(meta.song_matched_total)} 戸</div><div class="stat-sub">主戸 ${fmtNum(meta.song_matched_zhu)} ／ 客戸 ${fmtNum(meta.song_matched_ke)}</div>${songBreakNote}</div>
          <div class="stat-card"><div class="stat-lbl">八到里程エッジ</div><div class="stat-val">${fmtNum(meta.edge_count)} 件</div><div class="stat-sub">解決 ${fmtNum(meta.resolved_edge_count)}・未解決 ${fmtNum(meta.unresolved_edge_count != null ? meta.unresolved_edge_count : (meta.edge_count - meta.resolved_edge_count))} ・平均迂回比 ${avgT != null ? avgT.toFixed(2) : '—'}</div></div>
        </div>`;

        statsHtml += `<div class="section-subhead"><span>十道別 戸口の変遷と宋比較（現存34巻・欠巻6巻）</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">開元 → 元和 → 宋</span></div>`;
        for (const d of this.data.daos) {
          const change = pctChange(d.yuanhe_hu, d.kaiyuan_hu);
          const volLine = d.is_missing_dao
            ? `現存0巻・${(d.missing_vols || []).join('・')}全闕`
            : `${d.prefecture_count}州府・${d.county_count}県・${d.zhen_count}鎮${(d.missing_vols || []).length ? `（${d.missing_vols.join('・')}闕）` : ''}`;
          statsHtml += `<div class="pref-list-item" data-dao-id="${escHtml(d.id)}" style="align-items:flex-start;gap:6px;">
            <div style="min-width:0;">
              <strong><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${escHtml(d.tint || '#888')};margin-right:5px;${d.is_missing_dao ? 'opacity:0.45;' : ''}"></span>${escHtml(d.name)}</strong>
              <div style="font-size:10.5px;color:var(--text-muted);">${escHtml(volLine)}</div>
            </div>
            <div style="text-align:right;font-size:10.5px;line-height:1.5;font-variant-numeric:tabular-nums;flex:none;">
              <div style="color:#8a5a1f;">開元 ${fmtOrDash(d.kaiyuan_hu)}</div>
              <div style="color:var(--vermilion);">元和 ${fmtOrDash(d.yuanhe_hu)}${change != null ? ` <span style="font-size:10px;">(${fmtPct(change, 0)})</span>` : ''}</div>
              <div style="color:#1f496b;">宋 ${d.matched_song_count ? fmtOrDash(d.song_hu) + ' (' + d.matched_song_count + '州府)' : '対応なし'}</div>
            </div>
          </div>`;
        }

        statsEl.innerHTML = statsHtml;
        statsEl.onclick = (e) => {
          const item = e.target.closest('[data-dao-id]');
          if (item) this.selectDao(item.dataset.daoId, true);
        };

        headingEl.textContent = `収録州府一覧（${this.data.prefectures.length}州府）`;
        listHtml = this._prefListHtml(this.data.prefectures);
        listEl.innerHTML = listHtml;
        listEl.onclick = (e) => {
          const item = e.target.closest('.pref-list-item[data-pref-id]');
          if (item) {
            const p = this.prefById.get(item.dataset.prefId);
            if (p) this.openPrefectureDetail(p, true);
          }
        };
        return;
      }

      if (!daoObj) return;
      titleEl.textContent = daoObj.name;
      spanEl.textContent = daoObj.vols;
      seatEl.textContent = daoObj.capital;
      descEl.textContent = daoObj.desc;

      const prefs = this.data.prefectures.filter((p) => p.dao_id === daoObj.id);
      const zhens = this.data.zhen.filter((z) => (z.dao_ids || []).includes(daoObj.id));
      const sdaos = (daoObj.song_dao_ids || []).map((id) => this.songDaoById.get(id)).filter(Boolean);
      const change = pctChange(daoObj.yuanhe_hu, daoObj.kaiyuan_hu);

      statsHtml += `<div class="stat-grid-box">
        <div class="stat-card"><div class="stat-lbl">州府 / 管轄県 / 鎮</div><div class="stat-val">${daoObj.prefecture_count} 州府 / ${daoObj.county_count} 県</div><div class="stat-sub">${daoObj.listed_county_count && daoObj.listed_county_count !== daoObj.county_count ? `本文延べ ${daoObj.listed_county_count} 県・` : ''}現存${daoObj.extant_vol_count != null ? daoObj.extant_vol_count : '—'}巻・${daoObj.zhen_count} 鎮</div></div>
        <div class="stat-card"><div class="stat-lbl">開元戸 → 元和戸</div><div class="stat-val">${fmtOrDash(daoObj.kaiyuan_hu)} → ${fmtOrDash(daoObj.yuanhe_hu)}</div><div class="stat-sub">元和／開元 ${fmtPct(change)}（記載州府計）</div></div>
      </div>`;
      if (daoObj.missing_note) {
        statsHtml += `<div style="font-size:11px;color:#7a2e1d;background:rgba(181,69,47,0.08);border:1px solid rgba(181,69,47,0.22);border-radius:7px;padding:6px 8px;margin-bottom:8px;line-height:1.55;">※欠巻・伝写注記: ${escHtml(daoObj.missing_note)}</div>`;
      }

      if (sdaos.length) {
        statsHtml += `<div class="section-subhead" style="margin-top:2px;"><span>北宋『太平寰宇記』対応道</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">${daoObj.matched_song_count || 0}州府突合</span></div>`;
        for (const sd of sdaos) {
          statsHtml += `<div class="pref-list-item" data-song-dao-id="${escHtml(sd.id)}" style="align-items:center;">
            <div><strong style="color:#1f496b;">宋・${escHtml(sd.name)}</strong> <span style="font-size:10.5px;color:var(--text-muted);">${sd.prefecture_count}州府</span></div>
            <div style="font-size:10.5px;text-align:right;color:#1f496b;flex:none;">皇朝戸 ${fmtOrDash(sd.song_total_households)}<br/><span style="font-size:10px;color:var(--text-muted);">所引唐戸 ${fmtOrDash(sd.tang_households)}</span></div>
          </div>`;
        }
      }

      if (zhens.length) {
        statsHtml += `<div class="section-subhead"><span>節度使・觀察使・經略使など</span><span style="font-size:10.5px;font-weight:400;color:var(--text-muted);">${zhens.length}鎮</span></div>`;
        for (const z of zhens) {
          const zc = pctChange(z.yuanhe_hu, z.kaiyuan_hu);
          statsHtml += `<div class="pref-list-item" data-zhen-id="${escHtml(z.id)}" style="align-items:center;">
            <div style="min-width:0;"><strong>${escHtml(z.short || z.name)}</strong> <span style="font-size:10px;color:var(--text-muted);">${escHtml(z.type)}・${(z.states || []).length}州府</span></div>
            <div style="font-size:10.5px;text-align:right;color:var(--text-secondary);flex:none;">開元 ${fmtOrDash(z.kaiyuan_hu)} → 元和 ${fmtOrDash(z.yuanhe_hu)}${zc != null ? ` <span style="color:var(--vermilion)">(${fmtPct(zc, 0)})</span>` : ''}</div>
          </div>`;
        }
      }

      statsEl.innerHTML = statsHtml;
      statsEl.onclick = (e) => {
        const z = e.target.closest('[data-zhen-id]');
        if (z) {
          const obj = this.zhenById.get(z.dataset.zhenId);
          if (obj) this.openZhenDetail(obj, true);
          return;
        }
        const sd = e.target.closest('[data-song-dao-id]');
        if (sd) {
          const obj = this.songDaoById.get(sd.dataset.songDaoId);
          if (obj) this.openSongDaoDetail(obj, true);
        }
      };

      if (prefs.length) {
        headingEl.textContent = `収録州府一覧（${daoObj.name}・${prefs.length}州府）`;
        listEl.innerHTML = this._prefListHtml(prefs);
      } else {
        headingEl.textContent = `収録州府一覧（${daoObj.name}）`;
        listEl.innerHTML = `<div style="font-size:11.5px;line-height:1.7;color:var(--text-secondary);background:rgba(255,255,255,0.55);border:1px solid rgba(43,38,34,0.1);border-radius:8px;padding:8px 10px;">
          『元和郡県図志』の該当巻は現存せず、${escHtml(daoObj.name)}の州府項目は本データセットに含まれません。地図上の道境は北宋『太平寰宇記』の対応道などから補完した参考境界です。
        </div>`;
      }
      listEl.onclick = (e) => {
        const item = e.target.closest('.pref-list-item[data-pref-id]');
        if (item) {
          const p = this.prefById.get(item.dataset.prefId);
          if (p) this.openPrefectureDetail(p, true);
        }
      };
    }

    // ------------------------------------------------------------------
    // 検索
    // ------------------------------------------------------------------
    _runSearch(q, resList) {
      const hits = [];
      const qNorm = normalizeSearchText(q);
      if (!qNorm) {
        resList.classList.add('is-hidden');
        return;
      }
      const matches = (text) => text != null && normalizeSearchText(text).includes(qNorm);
      const MAX = 30;
      const add = (label, sub, act) => {
        if (hits.length < MAX) hits.push({ label, sub, act });
      };

      for (const d of this.data.daos) {
        if (hits.length >= MAX) break;
        if (matches(d.name) || matches(d.short) || matches(d.capital)) {
          add(
            `【唐・道】${d.name}（${d.vols}）`,
            `${d.capital} ｜ 州府 ${d.prefecture_count}・県 ${d.county_count}・鎮 ${d.zhen_count}`,
            () => this.selectDao(d.id, true)
          );
        }
      }
      for (const z of this.data.zhen) {
        if (hits.length >= MAX) break;
        if (matches(z.name) || matches(z.short) || (z.states || []).some((s) => matches(s))) {
          add(
            `【唐・鎮】${z.name}（${z.type}）`,
            `管轄: ${(z.states || []).slice(0, 8).join('・')}${(z.states || []).length > 8 ? ' ほか' : ''}`,
            () => this.openZhenDetail(z, true)
          );
        }
      }
      for (const p of this.data.prefectures) {
        if (hits.length >= MAX) break;
        const inCounties = (p.county_names || []).some((cn) => matches(cn));
        if (matches(p.name) || matches(p.short) || matches(p.seat) || matches(p.zhen) || inCounties) {
          add(
            `【唐・州府】${p.name}（${p.dao}・${p.vol}）`,
            `治所: ${p.seat || '郭下'} ｜ 開元 ${fmtOrDash(p.kaiyuan_hu)} → 元和 ${fmtOrDash(p.yuanhe_hu)}${
              p.song ? ` ｜ 宋・${p.song.name} ${fmtNum(p.song.total)}戸` : ' ｜ 宋突合なし'
            }`,
            () => this.openPrefectureDetail(p, true)
          );
        }
      }
      for (const c of this.data.counties) {
        if (hits.length >= MAX) break;
        if (matches(c.name) || (c.bare && c.bare !== c.name && matches(c.bare))) {
          add(
            `【唐・県】${c.name}（${c.prefecture}・${c.dao}）`,
            (c.intro_ja || c.intro || '').slice(0, 56),
            () => this.openCountyDetail(c, true)
          );
        }
      }
      for (const lm of this.data.landmarks) {
        if (hits.length >= MAX) break;
        if (matches(lm.n)) {
          add(
            `【${lm.c}】${lm.n}（${lm.p}${lm.cnty}）`,
            ((lm.desc_ja || lm.desc) || '').slice(0, 60),
            () => this.openLandmarkDetail(lm, true)
          );
        }
      }
      for (const sp of this.data.song_prefs) {
        if (hits.length >= MAX) break;
        if (matches(sp.name) || matches(sp.seat) || matches(sp.jun_name)) {
          add(
            `【北宋・州府】${sp.name}（${sp.dao}・${sp.vol}）`,
            `皇朝戸 ${fmtHouseholds(sp.total)}${sp.jun_name ? ` ｜ ${sp.jun_name}` : ''}`,
            () => this.openSongPrefDetail(sp, true)
          );
        }
      }
      for (const sd of this.data.song_daos) {
        if (hits.length >= MAX) break;
        if (matches(sd.name)) {
          add(
            `【北宋・道】${sd.name}（${sd.vols}）`,
            `州府 ${sd.prefecture_count} ｜ 皇朝戸 ${fmtOrDash(sd.song_total_households)}`,
            () => this.openSongDaoDetail(sd, true)
          );
        }
      }

      if (!hits.length) {
        resList.innerHTML = `<li style="padding:8px 12px;font-size:12px;color:var(--text-muted);">「${escHtml(q)}」に一致する項目はありません</li>`;
      } else {
        resList.innerHTML = hits
          .map(
            (h, i) => `<li class="search-res-item" data-idx="${i}" style="padding:7px 12px;cursor:pointer;border-bottom:1px solid rgba(43,38,34,0.07);">
            <div style="font-size:12.5px;font-weight:600;color:var(--text-main);">${escHtml(h.label)}</div>
            <div style="font-size:11px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escHtml(h.sub || '')}</div>
          </li>`
          )
          .join('');
        resList.querySelectorAll('.search-res-item').forEach((li) => {
          li.addEventListener('click', () => {
            const h = hits[Number(li.dataset.idx)];
            resList.classList.add('is-hidden');
            if (h) h.act();
          });
        });
      }
      resList.classList.remove('is-hidden');
    }

    // ------------------------------------------------------------------
    // 凡例
    // ------------------------------------------------------------------
    updateLegend() {
      const box = document.getElementById('map-key');
      if (!box) return;
      const m = this.displayMode;
      const meta = this.data.meta || {};
      const card = 'font-size:11px;line-height:1.6;background:rgba(251,248,241,0.92);border-radius:8px;border:1px solid rgba(43,38,34,0.15);padding:6px 10px;';

      if (m === 'compare') {
        const daoDots = this.data.daos
          .map(
            (d) =>
              `<span style="white-space:nowrap;margin-right:5px;"><span style="color:${escHtml(d.tint)};${d.is_missing_dao ? 'opacity:0.45;' : ''}">●</span>${escHtml(d.short || d.name)}${d.is_missing_dao ? '(欠)' : ''}</span>`
          )
          .join('');
        box.innerHTML = `<div style="${card}max-width:360px;">
          <strong>唐宋重畳比較</strong>　<span style="color:#b5452f">━</span> 唐・元和十道（模式領域・破線枠）　<span style="color:#2e5f85">┄</span> 北宋・宋初十三道／州府境（${fmtNum(meta.song_prefecture_count || 404)}州府軍監）<br/>
          <div style="margin:3px 0;">${daoDots}</div>
          <span style="font-size:10.5px;color:var(--text-muted);">上部の切替で「重ねる／唐のみ／宋のみ」。宋側は『太平寰宇記』2026-12-28確定版。道境ポリゴンは模式領域です。${this.activeDaoId !== 'ALL' ? '<br/>選択中の唐道に属する宋道・宋州府のみ表示。' : ''}</span>
        </div>`;
      } else if (m === 'household') {
        box.innerHTML = `<div style="${card}max-width:330px;">
          <strong>戸口バブル（円の面積＝戸数、同一縮尺）</strong><br/>
          <span style="color:#d98a3c">○</span> 開元戸（唐・開元末）　<span style="color:#2e5f85">◌</span> 宋皇朝戸（主戸＋客戸）<br/>
          <span style="color:#b5452f">●</span> 元和戸（唐・元和八年）<br/>
          <span style="font-size:10.5px;color:var(--text-muted);">欠測州府（開元${meta.kaiyuan_missing_count || 0}・元和${meta.yuanhe_missing_count || 0}）は0戸とせず非表示。バブルクリックで戸口比較カードを表示。</span>
        </div>`;
      } else if (m === 'network') {
        box.innerHTML = `<div style="${card}max-width:370px;">
          <strong>八到里程網・四至八到（唐里≈${TANG_LI_KM}km／宋里≈${SONG_LI_KM}km）</strong><br/>
          <span style="color:#2e7357">━</span> 唐八到：迂回比 0.7〜1.35（記載里程と直線実測が整合）<br/>
          <span style="color:#2e5f85">━</span> 唐八到：迂回比 &lt; 0.7（山地・河川など長距離迂回）<br/>
          <span style="color:#b5452f">━</span> 唐八到：迂回比 &gt; 1.35（伝写異同・直線短縮など）<br/>
          <span style="color:#2e5f85">┄</span> 宋四至八到（『太平寰宇記』${fmtNum(meta.song_edge_count || 2773)}辺・青破線）<br/>
          <span style="font-size:10.5px;color:var(--text-muted);">唐八到 ${fmtNum(meta.edge_count || 1618)}件（座標解決 ${fmtNum(meta.resolved_edge_count || 1426)}・未解決 ${fmtNum(meta.unresolved_edge_count != null ? meta.unresolved_edge_count : 192)}：欠巻側州や自然地物等）。自己ループ0件。</span>
        </div>`;
      } else if (m === 'landmarks') {
        const counts = {};
        for (const lm of this.data.landmarks) counts[lm.c] = (counts[lm.c] || 0) + 1;
        const cats = ['山岳', '水系', '故城', '関津', '陵墓', '祠廟', '古跡'];
        const items = cats
          .filter((c) => counts[c])
          .map(
            (c) =>
              `<span style="white-space:nowrap;margin-right:7px;${this.activeLmCat === c ? 'font-weight:700;text-decoration:underline;' : ''}"><span style="color:${LM_CAT_COLORS[c]}">●</span>${c} ${fmtNum(counts[c])}</span>`
          )
          .join('');
        box.innerHTML = `<div style="${card}max-width:380px;">
          <strong>山川・古跡 NER分布（${fmtNum(this.data.landmarks.length)}箇所）</strong><br/>
          ${items}<br/>
          <span style="font-size:10.5px;color:var(--text-muted);">上部のカテゴリボタンで抽出種別を絞り込み。拡大で名称ラベルを自動表示。</span>
        </div>`;
      } else {
        box.innerHTML = `<div style="${card}max-width:355px;">
          <strong>唐・元和八年 天下輿図</strong>（現存34巻・欠巻6巻）<br/>
          <span style="color:#b5452f">●</span> 三都 <span style="color:#8f3524">●</span> 府 <span style="color:#3a322b">●</span> 州（CHGIS） <span style="color:#6e5c4f">◌</span> 推定配置州（${meta.pref_estimated_count || 18}）<br/>
          <span style="color:#2e5f85">●</span> 管轄県（基準点） <span style="color:#4d6f8a">◌</span> 推定配置県（${meta.county_estimated_count || 505}） <span style="color:#6e5034">●</span> 山川古跡<br/>
          塗分け: 唐十道（淮南道は卷24全闕） ／ <span style="color:#8f3524">┄</span> 43鎮<br/>
          <span style="font-size:10.5px;color:var(--text-muted);">※道・鎮・州府ポリゴンは模式領域（実際の行政界ではない）。${this.activeDaoId !== 'ALL' ? '<br/>現在は選択中の道のみ表示。' : ''}</span>
        </div>`;
      }
    }

    // ------------------------------------------------------------------
    // ホバーツールチップ
    // ------------------------------------------------------------------
    _hoverHtmlFor(target) {
      const ds = target.dataset || {};
      if (ds.daoId) {
        const d = this.daoById.get(ds.daoId);
        if (!d) return '';
        return `<strong>唐・${escHtml(d.name)}</strong>（${escHtml(d.vols)}）<br/>${escHtml(d.capital)}<br/>${d.is_missing_dao ? '現存0巻・欠巻のため未収録' : `州府 ${d.prefecture_count}・県 ${d.county_count}・鎮 ${d.zhen_count}`}${d.missing_note ? `<br/><span style="color:#f0c9a8;">${escHtml(d.missing_note)}</span>` : ''}<br/>開元戸 ${fmtOrDash(d.kaiyuan_hu)} → 元和戸 ${fmtOrDash(d.yuanhe_hu)}${d.song_hu ? ` ／ 宋 ${fmtOrDash(d.song_hu)}` : ''}`;
      }
      if (ds.zhenId) {
        const z = this.zhenById.get(ds.zhenId);
        if (!z) return '';
        return `<strong>${escHtml(z.name)}</strong>（${escHtml(z.type)}）<br/>${escHtml(z.desc || '')}<br/>開元戸 ${fmtOrDash(z.kaiyuan_hu)} → 元和戸 ${fmtOrDash(z.yuanhe_hu)}${z.song_hu ? ` ／ 宋 ${fmtOrDash(z.song_hu)}` : ''}`;
      }
      if (ds.prefId) {
        const p = this.prefById.get(ds.prefId);
        if (!p) return '';
        let s = `<strong>${escHtml(p.name)}</strong>${p.coord_estimated ? ' <span style="color:#f0c9a8;">［推定配置］</span>' : ''}（唐・${escHtml(p.dao)} / ${escHtml(p.zhen || '')}・${escHtml(p.vol)}）<br/>治所: ${escHtml(p.seat || '記載なし')}・領県 ${p.county_names.length}<br/>開元戸 ${fmtOrDash(p.kaiyuan_hu)} → 元和戸 ${fmtOrDash(p.yuanhe_hu)}`;
        if (p.song) {
          s += `<br/><span style="color:#9fc7e8;">宋・${escHtml(p.song.name)}</span>（${escHtml(p.song.dao)}）皇朝戸 ${fmtOrDash(p.song.total)}（主 ${fmtOrDash(p.song.zhu)} / 客 ${fmtOrDash(p.song.ke)}）`;
        } else {
          s += `<br/><span style="color:#c9bfae;">宋『太平寰宇記』対応州府なし</span>`;
        }
        return s;
      }
      if (ds.songPrefId) {
        const sp = this.songPrefByName.get(ds.songPrefId);
        if (!sp) return '';
        const tp = this.songToTang.get(sp.name);
        let s = `<strong>宋・${escHtml(sp.name)}</strong>（${escHtml(sp.dao)}・${escHtml(sp.vol)}）<br/>皇朝戸 ${fmtOrDash(sp.total)}（主 ${fmtOrDash(sp.zhu)} / 客 ${fmtOrDash(sp.ke)}）`;
        if (tp) {
          s += `<br/><span style="color:#f0c9a8;">対応する唐州府: ${escHtml(tp.name)}</span>（${escHtml(tp.dao)}）<br/>唐 開元 ${fmtOrDash(tp.kaiyuan_hu)} → 元和 ${fmtOrDash(tp.yuanhe_hu)}`;
        } else {
          s += `<br/><span style="color:#c9bfae;">『元和郡県図志』対応州府なし</span>`;
        }
        return s;
      }
      if (ds.songDaoId) {
        const sd = this.songDaoById.get(ds.songDaoId);
        if (!sd) return '';
        return `<strong>宋・${escHtml(sd.name)}</strong>（${escHtml(sd.vols)}）<br/>${escHtml(sd.capital)}<br/>州府 ${sd.prefecture_count} ｜ 皇朝戸 ${fmtOrDash(sd.song_total_households)}（主 ${fmtOrDash(sd.song_zhu_households)} / 客 ${fmtOrDash(sd.song_ke_households)}）<br/>所引唐戸 ${fmtOrDash(sd.tang_households)}`;
      }
      if (ds.cntyIdx != null) {
        const c = this.data.counties[Number(ds.cntyIdx)];
        if (!c) return '';
        return `<strong>${escHtml(c.name)}</strong>${c.coord_estimated ? ' <span style="color:#f0c9a8;">［推定配置］</span>' : ''}（${escHtml(c.prefecture)}管轄・${escHtml(c.dao)}）<br/>${escHtml(c.coord_source || '')}`;
      }
      if (ds.lmIdx != null) {
        const lm = this.data.landmarks[Number(ds.lmIdx)];
        if (!lm) return '';
        return `<strong>【${escHtml(lm.c)}】${escHtml(lm.n)}</strong>（${escHtml(lm.p)} ${escHtml(lm.cnty)}）${lm.dir && lm.li != null ? `<br/>${escHtml(lm.dir)}へ ${fmtNum(lm.li)}里` : ''}`;
      }
      return '';
    }

    _showHoverTip(e, html) {
      this.hoverTip.innerHTML = html;
      this.hoverTip.classList.remove('is-hidden');
      this._moveHoverTip(e);
    }

    _moveHoverTip(e) {
      const rect = this._viewportRect || (this._viewportRect = this.viewportFrame.getBoundingClientRect());
      const x = Math.min(rect.width - 240, Math.max(6, e.clientX - rect.left + 14));
      const y = Math.max(10, e.clientY - rect.top - 28);
      this.hoverTip.style.left = `${x}px`;
      this.hoverTip.style.top = `${y}px`;
    }
  }

  window.addEventListener('DOMContentLoaded', () => {
    window.yuanheAtlasApp = new YuanheAtlasApp();
  });
})();
