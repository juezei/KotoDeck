// NextTrans 非侵入式 TyranoScript 翻译挂载器（卸载时删除本文件并还原 index.html）
(function () {
    "use strict";
    var LIVE_URL = "__LIVE_URL__";
    var PROJECT_ID = "__PROJECT_ID__";
    var INSTALLATION = "__INSTALLATION__";
    var RUNTIME_TOKEN = "__RUNTIME_TOKEN__";
    var CAPTURE_MISSED = __CAPTURE_MISSED__;
    var MAX_RETRIES = 3;
    var MAX_QUEUE = 80;
    var dict = Object.create(null);
    var livePending = [];
    var liveInflight = Object.create(null);
    var liveDone = Object.create(null);
    var liveRetries = Object.create(null);
    var liveFailed = Object.create(null);
    var liveTimer = null;
    var liveBackoffUntil = 0;
    var consecutiveFails = 0;
    var RE_CJK = /[\u4e00-\u9fff]/;
    var RE_KANA = /[\u3040-\u30ff]/;
    var RE_NEED = /[A-Za-z]{2,}|[\u3040-\u30ff]|[\uac00-\ud7af]/;

    function loadDict() {
        try {
            var xhr = new XMLHttpRequest();
            xhr.open("GET", "./data/nexttrans_dict.json", false);
            xhr.overrideMimeType("application/json");
            xhr.send(null);
            if (xhr.status === 200 || xhr.status === 0) {
                Object.assign(dict, JSON.parse(xhr.responseText || "{}"));
            }
        } catch (e) {
            console.warn("[NextTrans] Tyrano dict load failed:", e);
        }
    }

    function requeueOnFailure(batch) {
        consecutiveFails = Math.min(consecutiveFails + 1, 5);
        var delay = Math.min(30000, 3000 * Math.pow(2, consecutiveFails - 1));
        liveBackoffUntil = Date.now() + delay;
        for (var i = 0; i < batch.length; i++) {
            var k = batch[i];
            delete liveInflight[k];
            if (liveDone[k]) continue;
            var cnt = (liveRetries[k] || 0) + 1;
            liveRetries[k] = cnt;
            if (cnt <= MAX_RETRIES) {
                if (livePending.length < MAX_QUEUE && livePending.indexOf(k) < 0) {
                    livePending.push(k);
                }
            } else {
                liveFailed[k] = 1;
            }
        }
        if (livePending.length && !liveTimer) {
            liveTimer = setTimeout(flushLive, delay + 50);
        }
    }

    function flushLive() {
        liveTimer = null;
        if (!CAPTURE_MISSED || !LIVE_URL || !PROJECT_ID || !livePending.length) return;
        var now = Date.now();
        if (now < liveBackoffUntil) {
            liveTimer = setTimeout(flushLive, Math.max(200, liveBackoffUntil - now + 50));
            return;
        }
        var batch = livePending.splice(0, 8);
        for (var i = 0; i < batch.length; i++) liveInflight[batch[i]] = 1;
        var settled = false;
        function finishFail() {
            if (settled) return;
            settled = true;
            requeueOnFailure(batch);
        }
        try {
            var xhr = new XMLHttpRequest();
            xhr.open("POST", LIVE_URL.replace(/\/+$/, "") + "/api/runtime/translate", true);
            xhr.setRequestHeader("Content-Type", "application/json");
            xhr.timeout = 12000;
            xhr.onreadystatechange = function () {
                if (xhr.readyState !== 4 || settled) return;
                if (xhr.status === 200) {
                    settled = true;
                    var trs;
                    try {
                        var res = JSON.parse(xhr.responseText || "{}");
                        trs = res && res.translations;
                        if (!trs || typeof trs !== "object" || Array.isArray(trs)) {
                            throw new Error("Invalid runtime response");
                        }
                    } catch (e) {
                        requeueOnFailure(batch);
                        return;
                    }
                    consecutiveFails = 0;
                    for (var j = 0; j < batch.length; j++) {
                        var src = batch[j];
                        delete liveInflight[src];
                        if (Object.prototype.hasOwnProperty.call(trs, src) && trs[src]) dict[src] = trs[src];
                        liveDone[src] = 1;
                    }
                    if (livePending.length && !liveTimer) {
                        liveTimer = setTimeout(flushLive, 350);
                    }
                } else {
                    finishFail();
                }
            };
            xhr.onerror = xhr.ontimeout = finishFail;
            xhr.send(JSON.stringify({ project_id: PROJECT_ID, installation: INSTALLATION, source: "tyrano",
                runtime_token: RUNTIME_TOKEN, texts: batch }));
        } catch (e) {
            finishFail();
        }
    }

    function queueLive(text) {
        if (!CAPTURE_MISSED || !LIVE_URL || !PROJECT_ID) return;
        if (!text || text.length < 2 || text.length > 360) return;
        if (!RE_NEED.test(text) || (RE_CJK.test(text) && !RE_KANA.test(text))) return;
        if (liveDone[text] || liveInflight[text] || liveFailed[text]) return;
        if (livePending.indexOf(text) >= 0 || livePending.length >= MAX_QUEUE) return;
        livePending.push(text);
        if (!liveTimer) {
            var wait = Math.max(300, liveBackoffUntil - Date.now());
            liveTimer = setTimeout(flushLive, wait);
        }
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
