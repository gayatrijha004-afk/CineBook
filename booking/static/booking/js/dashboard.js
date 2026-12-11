(function () {
  if (!window.Chart) return;
  var d = JSON.parse(document.getElementById("cd").textContent), P = ["#f84464", "#0d1030", "#6366f1", "#f59e0b", "#10b981", "#06b6d4", "#8b5cf6", "#ef4444", "#84cc16", "#ec4899"];
  Chart.defaults.font.family = "Inter, system-ui, sans-serif"; Chart.defaults.maintainAspectRatio = false;
  function mk(id, cfg) { var el = document.getElementById(id); if (el) new Chart(el, cfg); }
  var t = d.trend;
  mk("c_trend", { type: "bar", data: { labels: t.labels, datasets: [
    { type: "line", label: "Revenue (₹)", data: t.revenue, borderColor: P[0], backgroundColor: P[0], tension: .3, yAxisID: "y" },
    { type: "bar", label: "Bookings", data: t.bookings, backgroundColor: "#c7d2fe", yAxisID: "y1" }] },
    options: { scales: { y: { position: "left", beginAtZero: true }, y1: { position: "right", beginAtZero: true, grid: { drawOnChartArea: false } } } } });
  mk("c_cancel", { type: "bar", data: { labels: t.labels, datasets: [{ label: "Confirmed", data: t.bookings, backgroundColor: P[4] }, { label: "Cancelled", data: t.cancelled, backgroundColor: P[7] }] } });
  mk("c_hours", { type: "bar", data: { labels: d.hours.labels, datasets: [{ label: "Bookings", data: d.hours.data, backgroundColor: P[0] }] }, options: { plugins: { legend: { display: false } } } });
  mk("c_movies", { type: "bar", data: { labels: d.movies.labels, datasets: [{ label: "Bookings", data: d.movies.data, backgroundColor: P[2] }] }, options: { indexAxis: "y", plugins: { legend: { display: false } } } });
  mk("c_theaters", { type: "pie", data: { labels: d.theaters.labels, datasets: [{ data: d.theaters.data, backgroundColor: P }] } });
  mk("c_pay", { type: "doughnut", data: { labels: d.payments.labels, datasets: [{ data: d.payments.data, backgroundColor: [P[4], P[7], P[3], P[2]] }] } });
  mk("c_users", { type: "bar", data: { labels: d.users.labels, datasets: [
    { type: "line", label: "Total users", data: d.users.total, borderColor: P[1], yAxisID: "y" },
    { type: "bar", label: "New users", data: d.users.new, backgroundColor: P[0], yAxisID: "y1" }] },
    options: { scales: { y: { position: "left" }, y1: { position: "right", grid: { drawOnChartArea: false } } } } });
})();
