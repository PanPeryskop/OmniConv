const PLAYER = (() => {
    async function call(tabId, name, args = [], frames = { allFrames: true }) {
        const target = { tabId, ...frames };
        await browser.scripting.executeScript({ target, files: ["player-page.js"] });
        return browser.scripting.executeScript({ target, func: (method, values) => globalThis.omniPlayer[method](...values), args: [name, args] });
    }

    async function find(tabId) {
        const results = await call(tabId, "find").catch(() => call(tabId, "find", [], {})).catch(() => []);
        const found = results.filter(item => item.result).map(item => ({ ...item.result, frameId: item.frameId || 0 }));
        found.sort((a, b) => Number(b.call) - Number(a.call) || Number(b.playing) - Number(a.playing) || b.size - a.size);
        if (!found.length) return null;
        const { frameId, address, call: isCall } = found[0];
        if (isCall) return { frameId, address: null, call: true };
        const isFile = OC.isWebUrl(address) && OC.isRecording(OC.extOf(OC.filenameFromUrl(address)));
        return { frameId, address: isFile ? address : null, call: false };
    }

    async function seek(tabId, seconds) {
        const player = await find(tabId);
        return Boolean(player) && (await call(tabId, "seek", [seconds], { frameIds: [player.frameId] }))[0].result === true;
    }

    const voice = (tabId, frameId, on) => call(tabId, "voice", [on], { frameIds: [frameId] });

    async function listen(tabId, frameId, onMessage, onEnd, method = "listen", rest = []) {
        const channel = `omniconv-sound:${OC.uid()}`;
        let line = null;
        const take = port => {
            if (port.name !== channel) return;
            browser.runtime.onConnect.removeListener(take);
            line = port;
            port.onMessage.addListener(onMessage);
            port.onDisconnect.addListener(onEnd);
        };
        const close = () => {
            browser.runtime.onConnect.removeListener(take);
            if (line) line.disconnect();
        };
        browser.runtime.onConnect.addListener(take);
        try {
            const [{ result, error }] = await call(tabId, method, [channel, ...rest], { frameIds: [frameId] });
            if (!result) throw error || new Error("No player");
        } catch (error) {
            close();
            throw error;
        }
        return close;
    }

    return { find, seek, listen, voice };
})();
