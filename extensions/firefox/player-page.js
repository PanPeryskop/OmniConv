globalThis.omniPlayer = globalThis.omniPlayer || (() => {
    const RATE = 16000;
    const PIECE = 4000;
    const LOUD = 0.0005;
    const PAUSE_MS = 3000;
    let stop = null;

    function players(root = document) {
        const inner = [...root.querySelectorAll("*")].filter(element => element.shadowRoot).flatMap(element => players(element.shadowRoot));
        return [...root.querySelectorAll("video, audio"), ...inner];
    }

    const sizeOf = media => media.clientWidth * media.clientHeight;
    const isBackdrop = media => media.muted && media.loop && !media.controls;
    const hasSource = media => Boolean(media.currentSrc || media.src || media.srcObject);

    function best() {
        return players().filter(media => hasSource(media) && !isBackdrop(media))
            .sort((a, b) => Number(a.paused) - Number(b.paused) || sizeOf(b) - sizeOf(a))[0] || null;
    }

    function find() {
        const media = best();
        return media && { playing: !media.paused, size: sizeOf(media), address: media.currentSrc || media.src || "" };
    }

    function seek(seconds) {
        const media = best();
        if (!media) return false;
        media.currentTime = Math.max(0, seconds - 1);
        media.play().catch(() => {});
        media.scrollIntoView({ behavior: "smooth", block: "center" });
        return true;
    }

    const place = () => location.origin + location.pathname + (new URLSearchParams(location.search).get("v") || "");

    function encoded(samples) {
        const bytes = new Uint8Array(Int16Array.from(samples).buffer);
        return btoa(String.fromCharCode(...bytes));
    }

    function listen(channel) {
        if (stop) stop();
        const media = best();
        if (!media) return false;
        const stream = media.captureStream();
        const context = new AudioContext();
        const node = context.createScriptProcessor(4096, 2, 1);
        const port = browser.runtime.connect({ name: channel });
        const step = context.sampleRate / RATE;
        const started = place();
        let source = null;
        let sum = 0;
        let count = 0;
        let due = step;
        let samples = [];
        let peak = 0;
        let endTimer = null;

        function attach() {
            const tracks = stream.getAudioTracks();
            if (source) source.disconnect();
            source = tracks.length ? context.createMediaStreamSource(new MediaStream(tracks)) : null;
            if (source) source.connect(node);
        }

        function finish(reason) {
            clearTimeout(endTimer);
            stop = null;
            node.onaudioprocess = null;
            stream.removeEventListener("addtrack", attach);
            media.removeEventListener("ended", onEnded);
            if (source) source.disconnect();
            context.close().catch(() => {});
            if (!reason) return;
            port.postMessage({ ended: true });
            port.disconnect();
        }

        function onEnded() {
            clearTimeout(endTimer);
            endTimer = setTimeout(() => {
                if (media.paused || media.ended) finish("ended");
            }, PAUSE_MS);
        }

        function send() {
            port.postMessage({ sound: encoded(samples), at: media.currentTime, rate: media.playbackRate, loud: peak > LOUD });
            samples = [];
            peak = 0;
        }

        node.onaudioprocess = event => {
            if (place() !== started) return finish("moved");
            if (media.paused || media.seeking) return;
            const channels = Array.from({ length: event.inputBuffer.numberOfChannels }, (_, index) => event.inputBuffer.getChannelData(index));
            for (let index = 0; index < channels[0].length; index += 1) {
                const value = channels.reduce((total, channelData) => total + channelData[index], 0) / channels.length;
                sum += value;
                count += 1;
                peak = Math.max(peak, Math.abs(value));
                due -= 1;
                if (due > 0) continue;
                samples.push(Math.max(-1, Math.min(1, sum / count)) * 32767);
                sum = 0;
                count = 0;
                due += step;
            }
            if (samples.length >= PIECE) send();
        };
        attach();
        stream.addEventListener("addtrack", attach);
        media.addEventListener("ended", onEnded);
        node.connect(context.destination);
        context.resume().catch(() => {});
        if (media.paused) media.play().catch(() => {});
        stop = finish;
        port.onDisconnect.addListener(() => finish());
        return true;
    }

    return { find, seek, listen };
})();
