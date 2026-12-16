(() => {
  const $ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  // Filter families by name.
  const filter = document.getElementById("filter");
  filter.addEventListener("input", () => {
    const q = filter.value.trim().toLowerCase();
    for (const section of $(".family")) {
      section.hidden = q !== "" && !section.dataset.name.includes(q);
    }
  });

  // One text for every face; empty restores each face's own sample.
  const text = document.getElementById("text");
  text.addEventListener("input", () => {
    for (const sample of $(".sample.primary")) {
      sample.textContent = text.value || sample.dataset.original;
    }
  });

  const size = document.getElementById("size");
  const applySize = () => document.documentElement.style.setProperty("--size", size.value + "px");
  size.addEventListener("input", applySize);
  applySize();

  // Variation axes: every slider of a face feeds its samples' settings.
  const applyAxes = (face) => {
    const settings = $(".axes input", face)
      .map((input) => `"${input.dataset.tag}" ${input.value}`)
      .join(", ");
    for (const sample of $(".sample", face)) sample.style.fontVariationSettings = settings;
    for (const input of $(".axes input", face)) {
      input.nextElementSibling.value = Number(input.value).toFixed(input.step < 1 ? 1 : 0);
    }
  };
  for (const face of $(".face")) {
    for (const input of $(".axes input", face)) input.addEventListener("input", () => applyAxes(face));
    for (const button of $(".instances button", face)) {
      button.addEventListener("click", () => {
        const coords = JSON.parse(button.dataset.coords);
        for (const input of $(".axes input", face)) {
          if (input.dataset.tag in coords) input.value = coords[input.dataset.tag];
        }
        applyAxes(face);
      });
    }
  }

  // OpenType features: switches apply to the whole family.
  for (const section of $(".family")) {
    const boxes = $(".features input", section);
    const applyFeatures = () => {
      section.style.fontFeatureSettings = boxes
        .map((box) => `"${box.dataset.tag}" ${box.checked ? 1 : 0}`)
        .join(", ") || "normal";
    };
    for (const box of boxes) box.addEventListener("change", applyFeatures);
    if (boxes.length) applyFeatures();
  }
})();
