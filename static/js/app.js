// Mode switching
function switchMode(mode) {
    // Update buttons
    document.querySelectorAll('.mode-btn').forEach(btn => {
        btn.classList.remove('active');
    });
    document.querySelector(`[data-mode="${mode}"]`).classList.add('active');
    
    // Update content
    document.querySelectorAll('.mode-content').forEach(content => {
        content.classList.remove('active');
    });
    document.getElementById(`${mode}-mode`).classList.add('active');
    
    // Clear results
    document.getElementById(`${mode}-results`).innerHTML = '';
}

// Process single query
async function processSingleQuery() {
    const query = document.getElementById('single-query').value.trim();
    const resultsDiv = document.getElementById('single-results');
    
    if (!query) {
        resultsDiv.innerHTML = '<div class="error-message">Please enter a query to analyze.</div>';
        return;
    }
    
    resultsDiv.innerHTML = '<div class="loading"><i class="fas fa-spinner"></i><p>Processing query...</p></div>';
    
    try {
        const response = await fetch('/api/process-query', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({ query: query })
        });
        
        const result = await response.json();
        
        if (response.ok) {
            displaySingleResult(result);
        } else {
            resultsDiv.innerHTML = `<div class="error-message">Error: ${result.error}</div>`;
        }
    } catch (error) {
        resultsDiv.innerHTML = `<div class="error-message">Error: ${error.message}</div>`;
    }
}

// Display single query result
function displaySingleResult(result) {
    const resultsDiv = document.getElementById('single-results');
    let html = '';
    
    // Decomposition Result
    html += '<div class="result-section">';
    html += `<h3>Decomposition <span class="status-badge status-${result.classification === 'ERROR' ? 'error' : 'success'}">${result.classification}</span></h3>`;
    
    html += '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 24px; margin-top: 20px;">';
    
    // Left column: Raw JSON
    html += '<div>';
    html += '<h4>JSON</h4>';
    html += `<div class="json-display">${JSON.stringify(result.decomposition, null, 2)}</div>`;
    html += '</div>';
    
    // Right column: Sub-queries
    html += '<div>';
    html += '<h4>Queries</h4>';
    html += `<div class="code-block"><pre>${escapeHtml(result.sql_query || 'null')}</pre></div>`;
    html += `<div class="code-block"><pre>${escapeHtml(result.llm_query || 'null')}</pre></div>`;
    html += '</div>';
    
    html += '</div>';
    html += '</div>';
    
    // Execution and Integration
    html += '<div class="result-section">';
    html += '<h3>Execution</h3>';
    
    // SQL Execution
    if (result.sql_query && result.sql_query.toLowerCase() !== 'null') {
        if (result.sql_executed) {
            html += '<div class="success-message">Query executed successfully</div>';
            if (result.fallback_info && result.fallback_info.strategy_used) {
                html += `<div class="info-message">Strategy: ${result.fallback_info.strategy_used} (Confidence: ${(result.fallback_info.confidence || 0).toFixed(2)})</div>`;
            }
            
            // Display SQL results table
            if (result.sql_results && result.sql_results.length > 0 && !result.sql_results[0].error) {
                html += '<h4>Results</h4>';
                html += generateTable(result.sql_results);
            }
        } else {
            html += '<div class="error-message">SQL execution failed</div>';
            if (result.sql_error) {
                html += `<div class="json-display">${JSON.stringify(result.sql_error, null, 2)}</div>`;
            }
        }
    } else {
        html += '<div class="info-message">No structured query to execute</div>';
    }
    
    // LLM Execution
    if (result.llm_query && result.llm_query.toLowerCase() !== 'null') {
        if (result.llm_executed) {
            html += '<div class="success-message">LLM answer generated</div>';
        }
    } else {
        html += '<div class="info-message">No unstructured query to process</div>';
    }
    
    html += '</div>';
    
    // Final Integrated Response
    html += '<div class="result-section">';
    html += '<h3>Response</h3>';
    html += `<div class="markdown-content">${formatMarkdown(result.integrated_response)}</div>`;
    html += '</div>';
    
    resultsDiv.innerHTML = html;
}

// Process batch queries
async function processBatchQueries() {
    const queriesText = document.getElementById('batch-queries').value.trim();
    const resultsDiv = document.getElementById('batch-results');
    
    const queries = queriesText.split('\n').filter(q => q.trim()).slice(0, 5);
    
    if (queries.length < 5) {
        resultsDiv.innerHTML = `<div class="error-message">Please provide 5 queries. Currently have ${queries.length}.</div>`;
        return;
    }
    
    resultsDiv.innerHTML = '<div class="loading"><i class="fas fa-spinner"></i><p>Processing batch queries...</p></div>';
    
    try {
        const response = await fetch('/api/process-batch', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({ queries: queries })
        });
        
        const result = await response.json();
        
        if (response.ok) {
            displayBatchResults(result);
        } else {
            resultsDiv.innerHTML = `<div class="error-message">Error: ${result.error}</div>`;
        }
    } catch (error) {
        resultsDiv.innerHTML = `<div class="error-message">Error: ${error.message}</div>`;
    }
}

// Display batch results
function displayBatchResults(result) {
    const resultsDiv = document.getElementById('batch-results');
    let html = '';
    
    // Summary Table
    html += '<div class="result-section">';
    html += '<h3>Summary</h3>';
    html += '<div class="table-container">';
    html += '<table class="summary-table">';
    html += '<thead><tr><th>#</th><th>Classification</th><th>SQL</th><th>LLM</th><th>Status</th></tr></thead>';
    html += '<tbody>';
    
    result.summary.forEach(row => {
        html += '<tr>';
        html += `<td>${row['Query #']}</td>`;
        html += `<td>${row.Classification}</td>`;
        html += `<td>${row['SQL Executed']}</td>`;
        html += `<td>${row['LLM Executed']}</td>`;
        html += `<td>${row.Status}</td>`;
        html += '</tr>';
    });
    
    html += '</tbody></table>';
    html += '</div>';
    html += '</div>';
    
    // Individual Results
    result.batch_results.forEach((item, idx) => {
        html += '<div class="result-section">';
        html += `<h3 class="expandable" onclick="toggleExpand('result-${idx}')">Query ${item.query_num}: ${item.query.substring(0, 50)}...</h3>`;
        html += `<div id="result-${idx}" class="collapsed">`;
        html += `<p style="color: #666; margin-bottom: 12px;">${escapeHtml(item.query)}</p>`;
        html += `<p><span class="status-badge status-${item.result.classification === 'ERROR' ? 'error' : 'success'}">${item.result.classification}</span></p>`;
        html += '</div>';
        html += '</div>';
    });
    
    // Download button
    html += '<div style="text-align: center; margin-top: 32px;">';
    html += '<button class="btn-primary" onclick="downloadResults()">Download JSON</button>';
    html += '</div>';
    
    // Store results globally for download
    window.batchResults = result;
    
    resultsDiv.innerHTML = html;
}

// Download results
async function downloadResults() {
    if (!window.batchResults) return;
    
    try {
        const response = await fetch('/api/download-results', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({ results: window.batchResults })
        });
        
        if (response.ok) {
            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `federation_batch_results_${new Date().toISOString().replace(/[:.]/g, '-')}.json`;
            document.body.appendChild(a);
            a.click();
            window.URL.revokeObjectURL(url);
            document.body.removeChild(a);
        }
    } catch (error) {
        alert('Error downloading results: ' + error.message);
    }
}

// Helper functions
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function generateTable(data) {
    if (!data || data.length === 0) return '<p>No data to display</p>';
    
    const headers = Object.keys(data[0]);
    let html = '<div class="table-container"><table><thead><tr>';
    headers.forEach(h => html += `<th>${h}</th>`);
    html += '</tr></thead><tbody>';
    
    data.forEach(row => {
        html += '<tr>';
        headers.forEach(h => {
            const value = row[h];
            html += `<td>${value !== null && value !== undefined ? escapeHtml(String(value)) : ''}</td>`;
        });
        html += '</tr>';
    });
    
    html += '</tbody></table></div>';
    return html;
}

function formatMarkdown(text) {
    if (!text) return '';
    // Simple markdown to HTML conversion
    return text
        .replace(/## (.*)/g, '<h2>$1</h2>')
        .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
        .replace(/\*(.*?)\*/g, '<em>$1</em>')
        .replace(/`(.*?)`/g, '<code>$1</code>')
        .replace(/\n/g, '<br>');
}

function toggleExpand(id) {
    const element = document.getElementById(id);
    element.classList.toggle('collapsed');
}

