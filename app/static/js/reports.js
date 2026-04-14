/**
 * Reports page filtering and interactivity.
 */

function filterReports() {
    const typeFilter = document.getElementById('filterType').value;
    const statusFilter = document.getElementById('filterStatus').value;

    document.querySelectorAll('.report-row').forEach(row => {
        const type = row.getAttribute('data-type');
        const status = row.getAttribute('data-status');
        const matchesType = typeFilter === 'all' || type === typeFilter;
        const matchesStatus = statusFilter === 'all' || status === statusFilter;
        row.style.display = (matchesType && matchesStatus) ? 'flex' : 'none';
    });
}
