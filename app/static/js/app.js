// Kisi bhi form par data-confirm="..." ho to submit se pehle puchta hai.
document.addEventListener("submit", function (event) {
  var message = event.target.getAttribute("data-confirm");
  if (message && !window.confirm(message)) {
    event.preventDefault();
  }
});