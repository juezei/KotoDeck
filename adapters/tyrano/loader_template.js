// NextTrans 非侵入式 TyranoScript 翻译挂载器（卸载时删除本文件并还原 index.html）
(function () {
    "use strict";
    var LIVE_URL = "__LIVE_URL__";
    var PROJECT_ID = "__PROJECT_ID__";
    var dict = {};
    var livePending = [];
    var liveAsked = Object.create(null);
    var liveTimer = null;
    var liveBackoffUntil = 0;
    var RE_CJK = /[\u4e00-\u9fff]/;
    var RE_NEED = /[A-Za-z]{2,}|[\u3040-\u30ff]|[\uac00-\ud7af]/;

    function loadDict() {
        try {
            var xhr = new XMLHttpRequest();
            xhr.open("GET", "./data/nexttrans_dict.json", false);
            xhr.overrideMimeType("application/json");
            xhr.send(null);
            if (xhr.status === 200 || xhr.status === 0) {
                dict = JSON.parse(xhr.responseText || "{}");
            }
        } catch (e) {
            console.warn("[NextTrans] Tyrano dict load failed:", e);
        }
    }

    function flushLive() {
        liveTimer = null;
        if (!LIVE_URL || !PROJECT_ID || !livePending.length) return;
        if (Date.now() < liveBackoffUntil) return;
        var batch = livePending.splice(0, 8);
        try {
            var xhr = new XMLHttpRequest();
            xhr.open("POST", LIVE_URL.replace(/\/+$/, "") + "/api/runtime/translate", true);
            xhr.setRequestHeader("Content-Type", "application/json");
            xhr.timeout = 12000;
            xhr.onreadystatechange = function () {
                if (xhr.readyState !== 4) return;
                if (xhr.status === 200) {
                    try {
                        var res = JSON.parse(xhr.responseText || "{}");
                        var trs = res.translations || {};
                        Object.keys(trs).forEach(function (k) {
                            if (trs[k]) dict[k] = trs[k];
                        });
                    } catch (e) {}
                } else {
                    liveBackoffUntil = Date.now() + 15000;
                }
                if (livePending.length && Date.now() >= liveBackoffUntil) {
                    liveTimer = setTimeout(flushLive, 350);
                }
            };
            xhr.onerror = xhr.ontimeout = function () {
                liveBackoffUntil = Date.now() + 15000;
            };
            xhr.send(JSON.stringify({ project_id: PROJECT_ID, texts: batch }));
        } catch (e) {
            liveBackoffUntil = Date.now() + 15000;
        }
    }

    function queueLive(text) {
        if (!LIVE_URL || !PROJECT_ID || Date.now() < liveBackoffUntil) return;
        if (!text || text.length < 2 || text.length > 360) return;
        if (RE_CJK.test(text) || !RE_NEED.test(text)) return;
        if (liveAsked[text] || livePending.length >= 80) return;
        liveAsked[text] = 1;
        livePending.push(text);
        if (!liveTimer) liveTimer = setTimeout(flushLive, 300);
    }

    function tr(text) {
        if (!text || typeof text !== "string") return text;
        if (Object.prototype.hasOwnProperty.call(dict, text)) return dict[text];
        var trimmed = text.trim();
        if (trimmed && trimmed !== text && Object.prototype.hasOwnProperty.call(dict, trimmed)) {
            return text.replace(trimmed, dict[trimmed]);
        }
        queueLive(trimmed || text);
        return text;
    }

    function injectCjkFont() {
        if (typeof document === "undefined" || !document.head) return;
        if (document.getElementById("nexttrans-tyrano-font")) return;
        var st = document.createElement("style");
        st.id = "nexttrans-tyrano-font";
        st.textContent = "body, .message_inner, .glink_button { font-family: 'Microsoft YaHei', 'PingFang SC', 'Noto Sans CJK SC', sans-serif !important; }";
        document.head.appendChild(st);
    }

    function patchTyrano() {
        var T = typeof window !== "undefined" ? window.TYRANO : (typeof global !== "undefined" ? global.TYRANO : null);
        if (!T || !T.kag || !T.kag.ftag || !T.kag.ftag.master_tag) return false;
        var mt = T.kag.ftag.master_tag;
        if (mt.__ntPatched) return true;
        mt.__ntPatched = true;

        if (mt.text && typeof mt.text.start === "function") {
            var _textStart = mt.text.start;
            mt.text.start = function (pm) {
                if (pm && typeof pm.val === "string") pm.val = tr(pm.val);
                return _textStart.call(this, pm);
            };
        }
        if (mt.glink && typeof mt.glink.start === "function") {
            var _glinkStart = mt.glink.start;
            mt.glink.start = function (pm) {
                if (pm && typeof pm.text === "string") pm.text = tr(pm.text);
                return _glinkStart.call(this, pm);
            };
        }
        if (mt.chara_ptext && typeof mt.chara_ptext.start === "function") {
            var _cpStart = mt.chara_ptext.start;
            mt.chara_ptext.start = function (pm) {
                if (pm && typeof pm.name === "string") pm.name = tr(pm.name);
                return _cpStart.call(this, pm);
            };
        }
        injectCjkFont();
        return true;
    }

    loadDict();
    if (!patchTyrano() && typeof setInterval === "function") {
        var tries = 0;
        var iv = setInterval(function () {
            tries++;
            if (patchTyrano() || tries >= 120) clearInterval(iv);
        }, 100);
    }
})();
