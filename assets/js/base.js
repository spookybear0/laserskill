function localizeTimes() {
    const browserTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

    document.querySelectorAll(".local-time").forEach(element => {
        const gameTimeZone = element.dataset.timezone;

        // show that the time has been converted to user's local timezone if the game timezone is different from the browser timezone
        if (gameTimeZone && gameTimeZone === browserTimeZone) {
            // remove the timezone from end of the text (if we are in PST remove the PST from "(datetime) PST")
            console.log('removing timezone from end of text for element', element);
            element.textContent = element.textContent.replace(/\s\w+$/, '');
        }
    });
}
function initDrawer() {
    const drawerCheckbox = document.getElementById('main-drawer');
    
    if (drawerCheckbox) {
        // get state from storage
        const isDrawerOpen = localStorage.getItem('drawer-open');
        
        // open if never set
        if (isDrawerOpen !== null) {
            drawerCheckbox.checked = isDrawerOpen === 'true';
        }

        // when toggled, save new state
        drawerCheckbox.addEventListener('change', (e) => {
            localStorage.setItem('drawer-open', e.target.checked);
        });
    }
}

document.addEventListener('DOMContentLoaded', () => {
    initDrawer();
    localizeTimes();
});

document.addEventListener("htmx:afterSwap", event => {
    localizeTimes();
});