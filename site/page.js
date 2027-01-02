const tip = document.getElementById("tip");

function show(bar, x, y) {
    const value = document.createElement("strong");
    value.textContent = bar.dataset.value;
    tip.replaceChildren(value, document.createTextNode(bar.dataset.about));
    tip.hidden = false;
    tip.style.left = Math.min(x + 14, innerWidth - tip.offsetWidth - 8) + "px";
    tip.style.top = Math.max(8, y - tip.offsetHeight - 10) + "px";
}

for (const bar of document.querySelectorAll(".bar")) {
    bar.addEventListener("pointermove", event => show(bar, event.clientX, event.clientY));
    bar.addEventListener("focus", () => {
        const box = bar.getBoundingClientRect();
        show(bar, box.left, box.top);
    });
    for (const leave of ["pointerleave", "blur"]) bar.addEventListener(leave, () => { tip.hidden = true; });
}
