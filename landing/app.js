(function () {
  var demo = document.getElementById("hero-demo");
  var wide = window.matchMedia && window.matchMedia("(min-width: 761px)").matches;
  var reduce =
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (demo && demo.dataset.gif && wide && !reduce) {
    var gif = new Image();
    gif.onload = function () {
      demo.src = demo.dataset.gif;
    };
    gif.src = demo.dataset.gif;
  }
})();

(function () {
  var buttons = document.querySelectorAll("button.copy[data-copy]");

  function fallback(text) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    document.body.removeChild(area);
    return ok;
  }

  buttons.forEach(function (button) {
    var source = document.querySelector(button.dataset.copy);
    var status = button.dataset.status ? document.getElementById(button.dataset.status) : null;
    if (!source) return;

    function confirm(copied) {
      if (!copied) {
        if (status) status.textContent = "Copy failed. Select the text and copy it.";
        return;
      }
      button.textContent = "Copied";
      if (status) status.textContent = "Copied to clipboard";
      window.clearTimeout(button.resetTimer);
      button.resetTimer = window.setTimeout(function () {
        button.textContent = "Copy";
        if (status) status.textContent = "";
      }, 2200);
    }

    button.addEventListener("click", function () {
      var text = source.textContent;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(
          function () {
            confirm(true);
          },
          function () {
            confirm(fallback(text));
          }
        );
      } else {
        confirm(fallback(text));
      }
    });
  });
})();
