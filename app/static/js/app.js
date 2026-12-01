// Progressive enhancement only: every action also works without JavaScript.
(function () {
  "use strict";

  // Copy buttons: <button data-copy="#element-id">
  document.querySelectorAll("[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var target = document.querySelector(button.getAttribute("data-copy"));
      if (!target || !navigator.clipboard) return;
      navigator.clipboard.writeText(target.textContent.trim()).then(function () {
        var original = button.textContent;
        button.textContent = "Copiado";
        setTimeout(function () { button.textContent = original; }, 1600);
      });
    });
  });

  // Confirmation for destructive forms: <form data-confirm="message">
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.getAttribute("data-confirm"))) event.preventDefault();
    });
  });

  // Keep only digits in 6-digit code inputs
  document.querySelectorAll("input[data-otp]").forEach(function (input) {
    input.addEventListener("input", function () {
      input.value = input.value.replace(/\D/g, "").slice(0, 6);
    });
  });
})();
