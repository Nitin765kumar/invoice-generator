// Registered / Unregistered chunne par GSTIN field dikhata ya chhupata hai.
// Ye sirf suvidha hai. Asli check hamesha server par hota hai.
(function () {
  var type = document.getElementById("registration_type");
  var group = document.getElementById("gstin-group");
  var gstin = document.getElementById("gstin");
  if (!type || !group || !gstin) {
    return;
  }

  function sync() {
    var registered = type.value === "registered";
    group.classList.toggle("d-none", !registered);
    gstin.required = registered;
    if (!registered) {
      gstin.value = "";
    }
  }

  type.addEventListener("change", sync);
  sync();
})();