document.addEventListener('DOMContentLoaded', function () {
  var form = document.getElementById('analyze-form');
  if (form) {
    form.querySelectorAll('input, textarea').forEach(function (el) {
      el.addEventListener('focus', function () {
        var status = document.getElementById('status');
        if (status && status.textContent.indexOf('Error') === -1) status.textContent = '';
      });
    });
  }
});
