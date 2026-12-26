const OmniPalette = (() => {
    const THEMES = { graphite: null, ocean: '#2f6fde', forest: '#2c7a5a', plum: '#7c53c3', clay: '#c05f3c', rose: '#bf4b78' };
    const HEX = /^#[0-9a-f]{6}$/i;
    const TEXT = 4.5;
    const CLEAR = 7;

    const toLinear = value => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
    const fromLinear = value => (value <= 0.0031308 ? value * 12.92 : 1.055 * value ** (1 / 2.4) - 0.055);
    const linear = hex => [1, 3, 5].map(at => toLinear(parseInt(hex.slice(at, at + 2), 16) / 255));

    function parts(hex) {
        const [r, g, b] = linear(hex);
        const [l, m, s] = [
            0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b, 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b, 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
        ].map(Math.cbrt);
        const [light, across, down] = [
            0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
        ];
        return { light, strength: Math.hypot(across, down), hue: Math.atan2(down, across) };
    }

    function channels(light, strength, hue) {
        const [across, down] = [strength * Math.cos(hue), strength * Math.sin(hue)];
        const [l, m, s] = [
            light + 0.3963377774 * across + 0.2158037573 * down, light - 0.1055613458 * across - 0.0638541728 * down, light - 0.0894841775 * across - 1.291485548 * down
        ].map(value => value ** 3);
        return [
            4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s
        ];
    }

    function color(light, strength, hue) {
        let found = channels(light, strength, hue);
        for (let kept = strength; kept > 0.001 && found.some(value => value < -0.0005 || value > 1.0005);) {
            kept *= 0.95;
            found = channels(light, kept, hue);
        }
        return `#${found.map(value => Math.round(fromLinear(Math.min(1, Math.max(0, value))) * 255).toString(16).padStart(2, '0')).join('')}`;
    }

    function brightness(hex) {
        const [r, g, b] = linear(hex);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    }

    function contrast(one, two) {
        const [low, high] = [brightness(one), brightness(two)].sort((a, b) => a - b);
        return (high + 0.05) / (low + 0.05);
    }

    function readable(light, strength, hue, ground, wanted) {
        const by = brightness(ground) > 0.18 ? -0.005 : 0.005;
        let found = color(light, strength, hue);
        while (contrast(found, ground) < wanted && light + by > 0 && light + by < 1) {
            light += by;
            found = color(light, strength, hue);
        }
        return found;
    }

    function shades(seed) {
        const { light, strength, hue } = parts(seed);
        const paper = readable(light, strength, hue, '#ffffff', TEXT);
        const made = (levels, tint, hardest, texts) => {
            const [primary, secondary, tertiary] = levels.map(level => color(level, tint, hue));
            const ground = color(hardest, tint, hue);
            const [strong, quiet, quieter, faint] = texts;
            const words = color(strong, tint / 2, hue);
            const accent = readable(light, strength, hue, ground, TEXT);
            return {
                '--bg-primary': primary, '--bg-secondary': secondary, '--bg-tertiary': tertiary, '--surface-solid': `${secondary}f2`,
                '--text-primary': words, '--text-secondary': readable(quiet, tint, hue, ground, CLEAR - 1), '--text-tertiary': readable(quieter, tint, hue, ground, CLEAR - 2), '--text-muted': readable(faint, tint, hue, ground, TEXT),
                '--accent-primary': accent, '--gradient-primary': `linear-gradient(135deg, ${words} 0%, ${accent} 100%)`, '--paper-accent': paper
            };
        };
        return {
            dark: made([0.155, 0.185, 0.215], Math.min(strength * 0.14, 0.016), 0.27, [0.975, 0.76, 0.7, 0.66]),
            light: made([0.992, 0.978, 0.962], Math.min(strength * 0.06, 0.008), 0.93, [0.2, 0.46, 0.49, 0.52])
        };
    }

    const seedOf = value => (HEX.test(value) ? value.toLowerCase() : THEMES[value] || null);

    function css(value) {
        const seed = seedOf(value);
        if (!seed) return '';
        return Object.entries(shades(seed)).map(([mode, values]) => `[data-theme="${mode}"]{${Object.entries(values).map(([name, shade]) => `${name}:${shade}`).join(';')}}`).join('');
    }

    return { themes: Object.keys(THEMES), known: value => value in THEMES || HEX.test(value), seedOf, shades, contrast, css };
})();
