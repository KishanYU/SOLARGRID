// Minimal Vanilla JavaScript helpers for SOLARGRID DBMS UI

function confirmDelete(message) {
    return window.confirm(message || "Are you sure you want to delete this record?");
}

document.addEventListener("DOMContentLoaded", function () {
    // Attach basic confirmation handler on forms with data-confirm attribute
    var confirmForms = document.querySelectorAll("form[data-confirm]");
    confirmForms.forEach(function (form) {
        form.addEventListener("submit", function (event) {
            var msg = form.getAttribute("data-confirm");
            if (!confirmDelete(msg)) {
                event.preventDefault();
            }
        });
    });

    // Basic client-side check for non-negative or positive numeric inputs
    var numericForms = document.querySelectorAll("form[data-validate-numbers]");
    numericForms.forEach(function (form) {
        form.addEventListener("submit", function (event) {
            var numberInputs = form.querySelectorAll('input[type="number"]');
            for (var i = 0; i < numberInputs.length; i++) {
                var input = numberInputs[i];
                var val = parseFloat(input.value);
                var minVal = input.min !== "" ? parseFloat(input.min) : null;
                if (isNaN(val) || (minVal !== null && val < minVal)) {
                    alert("Please enter a valid number for " + (input.name || "this field") + ".");
                    input.focus();
                    event.preventDefault();
                    return;
                }
            }
        });
    });
});
