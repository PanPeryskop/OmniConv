const fs = require('fs');
const http = require('http');

const FILM = process.env.FILM ? fs.readFileSync(process.env.FILM) : tone(16, 440);
const TYPE = process.env.FILM ? 'video/webm' : 'audio/wav';
const FILE = process.env.FILM ? 'film.webm' : 'film.wav';
const FACT = 'Latarnię zbudowali w 1867 roku dwaj bracia z Gdańska.';
const HEARD = 'W sekundzie 6 słychać ton 440 Hz.';
const answer = (text, quote) => ({ text: JSON.stringify({ found: true, overview: false, answer: text, quotes: [{ passage: 1, quote }] }) });
const RULES = [
    { match: '<question>\\s*Co słychać', steps: [answer('Słychać ton.', HEARD)] },
    { match: 'Latarnię zbudowali', steps: [{ text: JSON.stringify({ cards: [{ front: 'Kto zbudował latarnię?', back: 'Dwaj bracia z Gdańska', quote: FACT, passage: 1 }] }) }] }
];

function tone(seconds, frequency, rate = 22050) {
    const sound = Buffer.alloc(44 + seconds * rate * 2);
    sound.write('RIFF', 0);
    sound.writeUInt32LE(sound.length - 8, 4);
    sound.write('WAVEfmt ', 8);
    [[16, 16, 4], [1, 20, 2], [1, 22, 2], [rate, 24, 4], [rate * 2, 28, 4], [2, 32, 2], [16, 34, 2]].forEach(([value, at, size]) => sound.writeUIntLE(value, at, size));
    sound.write('data', 36);
    sound.writeUInt32LE(sound.length - 44, 40);
    for (let index = 0; index < seconds * rate; index += 1) sound.writeInt16LE(Math.round(Math.sin(2 * Math.PI * frequency * index / rate) * 9000), 44 + index * 2);
    return sound;
}

const film = source => `<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Film o tonie</title></head><body><h1>Film o tonie</h1><p>Opis filmu, który jest na tej stronie i ma kilka słów więcej.</p><div id="box"></div>
<script>const media = document.createElement('video'); media.controls = true; const show = src => { media.src = src; document.querySelector('#box').attachShadow({ mode: 'open' }).append(media); };
${source}; window.media = media;</script></body></html>`;

function serve(pages) {
    const server = http.createServer((req, res) => {
        const { pathname } = new URL(req.url, 'http://x');
        if (pathname.startsWith('/film.')) return res.writeHead(200, { 'Content-Type': TYPE, 'Content-Length': FILM.length }).end(FILM);
        const page = pages[pathname];
        return page ? res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }).end(page()) : res.writeHead(404).end();
    });
    return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({ url: `http://127.0.0.1:${server.address().port}`, stop: () => server.close() })));
}

async function startFilms() {
    const other = await serve({});
    const site = await serve({
        '/strumien': () => film(`fetch('/${FILE}').then(res => res.blob()).then(blob => show(URL.createObjectURL(blob)))`),
        '/plik': () => film(`show('${other.url}/${FILE}')`),
        '/artykul': () => `<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Latarnia morska</title></head><body><h1>Latarnia</h1><p id="fact">${FACT}</p><p>${'Wybrzeże jest zimą długie i ciche. '.repeat(20)}</p></body></html>`,
        '/slajd': () => '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Slajd</title></head><body style="margin:0;height:3000px"><p style="font:700 34px Arial;margin:620px 80px">MITOCHONDRIA PRODUCE ENERGY</p></body></html>'
    });
    return { url: site.url, stop: () => { site.stop(); other.stop(); } };
}

module.exports = { FACT, RULES, startFilms };
