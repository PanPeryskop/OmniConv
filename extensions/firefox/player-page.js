globalThis.omniPlayer = globalThis.omniPlayer || (() => {
    const RATE = 16000;
    const PIECE = 4000;
    const LOUD = 0.0005;
    const PAUSE_MS = 3000;
    const LOOK_MS = 1000;
    const ALONE_MS = 60000;
    const SPOKEN = 0.006;
    let stop = null;
    let setVoice = null;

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
        const call = voices().length > 0;
        const media = best();
        if (!media) return call ? { playing: true, size: 0, address: "", call } : null;
        return { call, playing: !media.paused, size: sizeOf(media), address: media.currentSrc || media.src || "" };
    }

    function seek(seconds) {
        const media = best();
        if (!media) return false;
        media.currentTime = Math.max(0, seconds - 1);
        media.play().catch(() => {});
        media.scrollIntoView({ behavior: "smooth", block: "center" });
        return true;
    }

    function voices() {
        const tracks = players().filter(media => !media.muted && media.srcObject && media.srcObject.getAudioTracks).flatMap(media => [...media.srcObject.getAudioTracks()]);
        return [...new Map(tracks.filter(track => track.readyState === "live").map(track => [track.id, track])).values()];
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

    function mono(context, merger, index) {
        const gain = context.createGain();
        gain.channelCount = 1;
        gain.channelCountMode = "explicit";
        gain.connect(merger, 0, index);
        return gain;
    }

    function shrinker(step) {
        let sum = 0;
        let count = 0;
        let due = step;
        return channel => {
            const samples = [];
            for (const value of channel) {
                sum += value;
                count += 1;
                due -= 1;
                if (due > 0) continue;
                samples.push(sum / count);
                sum = 0;
                count = 0;
                due += step;
            }
            return samples;
        };
    }

    const loudness = samples => Math.sqrt(samples.reduce((total, value) => total + value * value, 0) / samples.length);

    function call(channel, withVoice) {
        if (stop) stop();
        const context = new AudioContext();
        const merger = context.createChannelMerger(2);
        const node = context.createScriptProcessor(4096, 2, 1);
        const others = mono(context, merger, 0);
        const own = mono(context, merger, 1);
        const port = browser.runtime.connect({ name: channel });
        const smaller = [shrinker(context.sampleRate / RATE), shrinker(context.sampleRate / RATE)];
        const joined = new Map();
        let heard = [[], []];
        let voice = null;
        let wanted = 0;
        let aloneSince = null;
        let started = false;

        function release() {
            if (!voice) return;
            voice.source.disconnect();
            voice.stream.getTracks().forEach(track => track.stop());
            voice = null;
        }

        async function speak(on) {
            const turn = ++wanted;
            release();
            if (!on) return true;
            let stream = null;
            try {
                stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
                const source = context.createMediaStreamSource(stream);
                if (turn !== wanted) throw new Error("Too late");
                source.connect(own);
                voice = { stream, source };
                return true;
            } catch {
                if (stream) stream.getTracks().forEach(track => track.stop());
                if (turn === wanted && stop === finish) port.postMessage({ noVoice: true });
                return false;
            }
        }

        function join() {
            const tracks = new Map(voices().map(track => [track.id, track]));
            for (const [id, source] of joined) {
                if (tracks.has(id)) continue;
                source.disconnect();
                joined.delete(id);
            }
            for (const [id, track] of tracks) {
                if (joined.has(id)) continue;
                const source = context.createMediaStreamSource(new MediaStream([track]));
                source.connect(others);
                joined.set(id, source);
            }
            if (joined.size) {
                started = true;
                aloneSince = null;
            } else if (started) {
                aloneSince = aloneSince || Date.now();
                if (Date.now() - aloneSince > ALONE_MS) finish("over");
            }
        }

        function finish(reason) {
            clearInterval(timer);
            wanted += 1;
            stop = null;
            setVoice = null;
            node.onaudioprocess = null;
            release();
            joined.forEach(source => source.disconnect());
            context.close().catch(() => {});
            if (!reason) return;
            port.postMessage({ over: true });
            port.disconnect();
        }

        function send() {
            const [theirs, mine] = heard;
            const levels = [loudness(theirs), loudness(mine)];
            const whole = theirs.map((value, index) => Math.max(-1, Math.min(1, value + mine[index])) * 32767);
            port.postMessage({ sound: encoded(whole), loud: Math.max(...levels) > LOUD, mine: levels[1] > SPOKEN && levels[1] > levels[0] });
            heard = [[], []];
        }

        node.onaudioprocess = event => {
            if (!joined.size) return;
            [0, 1].forEach(index => { heard[index].push(...smaller[index](event.inputBuffer.getChannelData(index))); });
            if (heard[0].length >= PIECE) send();
        };
        merger.connect(node);
        node.connect(context.destination);
        context.resume().catch(() => {});
        const timer = setInterval(join, LOOK_MS);
        stop = finish;
        setVoice = speak;
        port.onDisconnect.addListener(() => { if (stop === finish) finish(); });
        join();
        if (withVoice) speak(true);
        return true;
    }

    const voice = on => (setVoice ? setVoice(on) : false);

    return { find, seek, listen, call, voice };
})();
