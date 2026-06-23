let jobTable = [];
let currentJobId = null;

async function readJobTableFromFile() {
    try {
        const response = await window.electron.ipcRenderer.invoke('read-job-table');
        if (response.success) {
            jobTable = response.data.jobTable;
            currentJobId = response.data.currentJobId;
            updateTable();
        } else {
            console.error('Error reading job table:', response.error);
        }
    } catch (error) {
        console.error('Error invoking read-job-table:', error);
    }
}

readJobTableFromFile();

function updateTable() {
    let tableBody = document.querySelector('.job-table tbody');
    tableBody.innerHTML = '';

    jobTable.sort((a, b) => b.id - a.id);

    jobTable.forEach(job => {
        let row = document.createElement('tr');

        let currentJobCell = document.createElement('td');
        currentJobCell.className = 'current-job';
        if (job.id === currentJobId) {
            currentJobCell.textContent = '=>';
        }
        row.appendChild(currentJobCell);

        let dateCell = document.createElement('td');
        dateCell.textContent = job.date;
        row.appendChild(dateCell);

        let idCell = document.createElement('td');
        idCell.textContent = job.id;
        idCell.className = 'job-id clickable'; 
        row.appendChild(idCell);

        let resultCell = document.createElement('td');
        let resultDiv = document.createElement('div');
        resultDiv.className = `result-${job.result.toLowerCase()}`;
        resultDiv.textContent = job.result;
        resultCell.appendChild(resultDiv);
        row.appendChild(resultCell);

        let reportCell = document.createElement('td');
        if (job.report && job.report !== '') {
            let reportLink = document.createElement('a');
            reportLink.href = job.report;
            reportLink.textContent = 'Report';
            reportLink.addEventListener('click', function(event) {
                event.preventDefault();
                window.electron.ipcRenderer.send('open-report', job.report);
            });

            reportCell.appendChild(reportLink);
        }

        row.appendChild(reportCell);
        tableBody.appendChild(row);
    });

    document.querySelectorAll('.job-id').forEach(cell => {
        cell.addEventListener('click', function() {
            const jobId = parseInt(this.textContent);
            const job = jobTable.find(j => j.id === jobId);
            if (job) {
                document.dispatchEvent(new CustomEvent('job-id-clicked', { detail: job }));
            }
        });
    });
}

async function onCurrentJobCompleted(result) {
    let currentJob = jobTable.find(job => job.id === currentJobId);
    if (currentJob) {
        currentJob.status = 'completed';
        currentJobId = null;
        if (result) {
            currentJob.result = 'Success';
        } else {
            currentJob.result = 'Fail';
        }
        const response = await window.electron.ipcRenderer.invoke('update-job-status', currentJob);
        readJobTableFromFile();
        console.log('Job completed:', currentJob);
    }
}

document.addEventListener('view-loaded', (event) => {
    if (event.detail.view === 'view_status') {
        readJobTableFromFile();
    }
});

