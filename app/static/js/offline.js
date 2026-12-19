(() => {
    const texts = {
        pl: ['OmniConv nie działa', 'Uruchom OmniConv na komputerze i spróbuj ponownie.', 'Spróbuj ponownie'],
        de: ['OmniConv läuft nicht', 'Starte OmniConv auf dem Computer und versuche es erneut.', 'Erneut versuchen']
    }[navigator.language.slice(0, 2)];
    if (texts) ['title', 'text', 'retry'].forEach((id, index) => { document.getElementById(id).textContent = texts[index]; });
    document.getElementById('retry').addEventListener('click', () => location.reload());
})();
