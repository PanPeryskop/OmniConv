(() => {
    const TEXTS = {
        en: {
            enter: 'Enter the access code', open: 'Open OmniConv',
            where: 'You will find the code on the computer running OmniConv, under "Phone".',
            off: 'Access from other devices is turned off. Turn it on in OmniConv on the computer, under "Phone".',
            connect_wrong_code: 'Wrong code. Check it on the computer and try again.',
            connect_blocked: 'Too many wrong codes. Try again in 10 minutes.'
        },
        pl: {
            enter: 'Wpisz kod dostępu', open: 'Otwórz OmniConv',
            where: 'Kod znajdziesz na komputerze z OmniConv, pod przyciskiem „Telefon”.',
            off: 'Dostęp z innych urządzeń jest wyłączony. Włącz go w OmniConv na komputerze, pod przyciskiem „Telefon”.',
            connect_wrong_code: 'Zły kod. Sprawdź go na komputerze i spróbuj ponownie.',
            connect_blocked: 'Za dużo błędnych kodów. Spróbuj ponownie za 10 minut.'
        },
        de: {
            enter: 'Zugangscode eingeben', open: 'OmniConv öffnen',
            where: 'Den Code findest du auf dem Computer mit OmniConv unter „Handy“.',
            off: 'Der Zugriff von anderen Geräten ist aus. Schalte ihn in OmniConv auf dem Computer unter „Handy“ ein.',
            connect_wrong_code: 'Falscher Code. Sieh auf dem Computer nach und versuche es erneut.',
            connect_blocked: 'Zu viele falsche Codes. Versuche es in 10 Minuten erneut.'
        }
    };
    const language = (navigator.language || 'en').slice(0, 2);
    const texts = TEXTS[language] || TEXTS.en;
    document.documentElement.lang = TEXTS[language] ? language : 'en';
    document.querySelectorAll('[data-text]').forEach(el => { el.textContent = texts[el.dataset.text]; });
})();
