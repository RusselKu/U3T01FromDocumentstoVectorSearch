document.addEventListener('DOMContentLoaded', () => {
    const API = '/api/v1';
    const $ = (id) => document.getElementById(id);

    // --- Elements ---
    const dropZone = $('dropZone');
    const fileInput = $('fileInput');
    const fileInfo = $('fileInfo');
    const btnUpload = $('btnUpload');
    const statusCard = $('statusCard');
    const jobStatusBadge = $('jobStatusBadge');
    const progressBar = $('progressBar');
    const statusMessageText = $('statusMessageText');
    const timeElapsed = $('timeElapsed');
    const extractedTextarea = $('extractedTextarea');
    const historyTableBody = $('historyTableBody');

    const UPLOAD_LABEL = '<i class="fa-solid fa-feather-pointed"></i> Iniciar Procesamiento Asíncrono';

    let selectedFile = null;
    let currentJobId = null;
    let pollInterval = null;
    let historyTimer = null;
    let startTime = null;
    let modelsByKey = {};

    // --- Helpers ---
    function escapeHtml(value) {
        return String(value ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    async function apiFetch(path, options = {}) {
        const res = await fetch(`${API}${path}`, options);
        let body = null;
        try { body = await res.json(); } catch { body = null; }
        if (!res.ok) {
            let detail = body && body.detail;
            if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join('; ');
            throw new Error(detail || `HTTP ${res.status}`);
        }
        return body;
    }

    let toastTimer = null;
    function showToast(message, kind = 'ok') {
        const toast = $('toast');
        toast.textContent = message;
        toast.className = `toast toast-${kind}`;
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => toast.classList.add('hidden'), 4500);
    }

    function statusBadge(status) {
        return `<span class="badge badge-${escapeHtml(status.toLowerCase())}">${escapeHtml(status)}</span>`;
    }

    function setBadge(el, status) {
        el.className = `badge badge-${status.toLowerCase()}`;
        el.textContent = status;
    }

    // --- Drag & drop ---
    dropZone.addEventListener('click', () => fileInput.click());
    dropZone.addEventListener('dragover', (e) => { e.preventDefault(); dropZone.classList.add('dragover'); });
    dropZone.addEventListener('dragleave', () => dropZone.classList.remove('dragover'));
    dropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropZone.classList.remove('dragover');
        if (e.dataTransfer.files.length > 0) handleFileSelect(e.dataTransfer.files[0]);
    });
    fileInput.addEventListener('change', (e) => {
        if (e.target.files.length > 0) handleFileSelect(e.target.files[0]);
    });

    function handleFileSelect(file) {
        selectedFile = file;
        $('fileNameDisplay').textContent = file.name;
        $('fileSizeDisplay').textContent = `(${(file.size / (1024 * 1024)).toFixed(2)} MB)`;
        dropZone.querySelector('.drop-zone-content').classList.add('hidden');
        fileInfo.classList.remove('hidden');
        btnUpload.disabled = false;
    }

    function resetFileSelection() {
        selectedFile = null;
        fileInput.value = '';
        dropZone.querySelector('.drop-zone-content').classList.remove('hidden');
        fileInfo.classList.add('hidden');
        btnUpload.disabled = true;
    }

    $('btnRemoveFile').addEventListener('click', (e) => {
        e.stopPropagation();
        resetFileSelection();
    });

    // --- Upload ---
    btnUpload.addEventListener('click', async () => {
        if (!selectedFile) return;
        const formData = new FormData();
        formData.append('file', selectedFile);

        btnUpload.disabled = true;
        btnUpload.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Subiendo...';
        try {
            const data = await apiFetch('/documents/upload', { method: 'POST', body: formData });
            currentJobId = data.job_id;
            showStatusCard(data);
            startPollingStatus(currentJobId);
            resetFileSelection();
            fetchJobHistory();
        } catch (err) {
            showToast(`Error al subir: ${err.message}`, 'error');
            btnUpload.disabled = false;
        } finally {
            btnUpload.innerHTML = UPLOAD_LABEL;
        }
    });

    function showStatusCard(job) {
        statusCard.classList.remove('hidden');
        $('jobIdText').textContent = `ID: ${job.job_id}`;
        $('fileFormatBadge').textContent = (job.file_format || '-').toUpperCase();
        $('chunkCountText').textContent = job.chunk_count ?? 0;
        setBadge(jobStatusBadge, job.status);
        progressBar.style.width = `${job.progress_percent ?? 5}%`;
        statusMessageText.textContent = job.status_message || '';
        hideResultPanel();
        startTime = Date.now();
    }

    function hideResultPanel() {
        $('emptyResultState').classList.remove('hidden');
        $('metadataGrid').classList.add('hidden');
        $('textContainer').classList.add('hidden');
        $('resultActions').classList.add('hidden');
    }

    function startPollingStatus(jobId) {
        if (pollInterval) clearInterval(pollInterval);
        pollInterval = setInterval(async () => {
            if (document.hidden) return;
            try {
                const job = await apiFetch(`/jobs/${jobId}`);
                setBadge(jobStatusBadge, job.status);
                progressBar.style.width = `${job.progress_percent}%`;
                statusMessageText.textContent = job.status_message;
                $('chunkCountText').textContent = job.chunk_count;
                if (startTime) timeElapsed.textContent = `${((Date.now() - startTime) / 1000).toFixed(1)}s`;

                if (job.status === 'COMPLETED') {
                    clearInterval(pollInterval);
                    if (job.processing_duration_sec) timeElapsed.textContent = `${job.processing_duration_sec}s`;
                    fetchJobResult(jobId);
                    fetchJobHistory();
                } else if (job.status === 'FAILED') {
                    clearInterval(pollInterval);
                    statusMessageText.textContent = `Error: ${job.error_message || 'Fallo en el procesamiento'}`;
                    fetchJobHistory();
                }
            } catch (e) {
                clearInterval(pollInterval);
                statusMessageText.textContent = e.message;
            }
        }, 1000);
    }

    async function fetchJobResult(jobId) {
        try {
            const data = await apiFetch(`/jobs/${jobId}/result`);
            $('emptyResultState').classList.add('hidden');
            $('metadataGrid').classList.remove('hidden');
            $('textContainer').classList.remove('hidden');
            $('resultActions').classList.remove('hidden');

            extractedTextarea.value = data.extracted_text || data.error_message || 'Sin contenido de texto detectado.';
            const meta = data.extracted_metadata || {};
            $('metaWords').textContent = meta.word_count || 0;
            $('metaLang').textContent = (meta.detected_language || 'N/A').toUpperCase();
            $('metaReadTime').textContent = `${meta.estimated_reading_time_min || 0} min`;
            $('metaChunks').textContent = data.chunk_count ?? 0;
        } catch (e) {
            console.warn('Resultado no disponible:', e.message);
        }
    }

    $('btnCopyText').addEventListener('click', () => {
        navigator.clipboard.writeText(extractedTextarea.value);
        $('btnCopyText').innerHTML = '<i class="fa-solid fa-check"></i> ¡Copiado!';
        setTimeout(() => { $('btnCopyText').innerHTML = '<i class="fa-solid fa-copy"></i> Copiar'; }, 2000);
    });

    $('btnDownloadText').addEventListener('click', () => {
        const blob = new Blob([extractedTextarea.value], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `extraido_${currentJobId || 'documento'}.txt`;
        a.click();
        URL.revokeObjectURL(url);
    });

    // --- Documents table + lifecycle ---
    async function fetchJobHistory() {
        try {
            const data = await apiFetch('/jobs?limit=100');
            renderHistoryTable(data.jobs);
            $('historyFooter').textContent =
                `${data.total} documento(s) · ${data.jobs.filter((j) => j.is_active).length} activo(s) en esta vista`;

            // Keep refreshing while something is still being processed.
            clearTimeout(historyTimer);
            if (data.jobs.some((j) => j.status === 'PENDING' || j.status === 'PROCESSING')) {
                historyTimer = setTimeout(() => {
                    if (!document.hidden) fetchJobHistory();
                }, 3000);
            }
        } catch (e) {
            historyTableBody.innerHTML =
                `<tr><td colspan="8" class="text-center">No se pudo cargar la lista: ${escapeHtml(e.message)}</td></tr>`;
        }
    }

    function renderHistoryTable(jobs) {
        if (jobs.length === 0) {
            historyTableBody.innerHTML = '<tr><td colspan="8" class="text-center">No hay documentos registrados.</td></tr>';
            return;
        }
        historyTableBody.innerHTML = jobs.map((j) => {
            const id = escapeHtml(j.job_id);
            const activeBadge = j.is_active
                ? '<span class="badge badge-active">Activo</span>'
                : '<span class="badge badge-inactive">Inactivo</span>';
            const toggle = j.is_active
                ? `<button class="btn-row" data-action="deactivate" data-id="${id}"><i class="fa-solid fa-eye-slash"></i> Desactivar</button>`
                : `<button class="btn-row" data-action="activate" data-id="${id}"><i class="fa-solid fa-eye"></i> Reactivar</button>`;
            return `
            <tr class="${j.is_active ? '' : 'row-inactive'}">
                <td>
                    <strong>${escapeHtml(j.filename)}</strong>
                    <div class="job-id-small">${id.substring(0, 8)}… · ${escapeHtml(j.file_format.toUpperCase())}</div>
                </td>
                <td>${statusBadge(j.status)}</td>
                <td>
                    <div class="mini-progress"><div style="width:${Number(j.progress_percent) || 0}%"></div></div>
                    <span class="mini-progress-label">${Number(j.progress_percent) || 0}%</span>
                </td>
                <td class="mono">${Number(j.chunk_count) || 0}</td>
                <td>${activeBadge}</td>
                <td class="mono">${(j.file_size_bytes / 1024).toFixed(1)} KB</td>
                <td>${escapeHtml(new Date(j.created_at + (j.created_at.endsWith('Z') ? '' : 'Z')).toLocaleString())}</td>
                <td class="col-actions">
                    <button class="btn-row" data-action="view" data-id="${id}"><i class="fa-solid fa-file-lines"></i> Ver</button>
                    ${toggle}
                    <button class="btn-row btn-danger" data-action="delete" data-id="${id}" data-name="${escapeHtml(j.filename)}"><i class="fa-solid fa-trash"></i> Eliminar</button>
                </td>
            </tr>`;
        }).join('');
    }

    historyTableBody.addEventListener('click', async (e) => {
        const btn = e.target.closest('button[data-action]');
        if (!btn) return;
        const { action, id, name } = btn.dataset;

        if (action === 'view') {
            currentJobId = id;
            try {
                const job = await apiFetch(`/jobs/${id}`);
                showStatusCard(job);
                if (job.status === 'PENDING' || job.status === 'PROCESSING') startPollingStatus(id);
                else fetchJobResult(id);
                window.scrollTo({ top: 0, behavior: 'smooth' });
            } catch (err) {
                showToast(err.message, 'error');
            }
            return;
        }

        if (action === 'delete') {
            const ok = window.confirm(
                `¿Eliminar "${name}"?\n\nSe borrarán el documento, todos sus chunks, sus embeddings (3 modelos) y el archivo en storage. Esta acción no se puede deshacer.`
            );
            if (!ok) return;
        }

        btn.disabled = true;
        try {
            const result = action === 'delete'
                ? await apiFetch(`/documents/${id}`, { method: 'DELETE' })
                : await apiFetch(`/documents/${id}/${action}`, { method: 'PATCH' });
            showToast(result.message, 'ok');
            if (action === 'delete' && currentJobId === id) {
                statusCard.classList.add('hidden');
                hideResultPanel();
                currentJobId = null;
            }
            fetchJobHistory();
        } catch (err) {
            showToast(`Error: ${err.message}`, 'error');
            btn.disabled = false;
        }
    });

    $('btnRefreshHistory').addEventListener('click', fetchJobHistory);

    // --- Models ---
    async function loadModels() {
        try {
            const models = await apiFetch('/models');
            modelsByKey = Object.fromEntries(models.map((m) => [m.key, m]));
            const options = models.map((m) =>
                `<option value="${escapeHtml(m.key)}">${escapeHtml(m.key)} · ${escapeHtml(m.dimension)}d</option>`
            ).join('');
            $('searchModel').innerHTML = options;
            $('agentModel').insertAdjacentHTML('beforeend', options);
            if (modelsByKey.e5) $('searchModel').value = 'e5';
            renderModelInfo();
        } catch (e) {
            $('modelInfo').textContent = `No se pudieron cargar los modelos: ${e.message}`;
        }
    }

    function renderModelInfo() {
        const m = modelsByKey[$('searchModel').value];
        if (!m) return;
        $('modelInfo').innerHTML =
            `<code>${escapeHtml(m.repo_id)}</code> · columna <code>${escapeHtml(m.column_name)}</code> · ` +
            `${m.is_asymmetric ? 'asimétrico (query:/passage:)' : 'simétrico'} — ${escapeHtml(m.description)}`;
    }
    $('searchModel').addEventListener('change', renderModelInfo);

    // --- Semantic search ---
    $('searchForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const query = $('searchQuery').value.trim();
        if (!query) return;
        const model = $('searchModel').value;
        const topK = Math.min(50, Math.max(1, parseInt($('searchTopK').value, 10) || 5));

        const btn = $('btnSearch');
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Buscando…';
        $('searchResults').innerHTML = '';
        const started = performance.now();
        try {
            const data = await apiFetch('/search', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ query, model, top_k: topK }),
            });
            const ms = Math.round(performance.now() - started);
            const meta = $('searchMeta');
            meta.classList.remove('hidden');
            meta.innerHTML =
                `<strong>${data.total_results}</strong> resultado(s) con <code>${escapeHtml(data.model_repo_id)}</code> en ${ms} ms`;
            renderSearchResults(data.results);
        } catch (err) {
            $('searchMeta').classList.add('hidden');
            $('searchResults').innerHTML = `<div class="empty-inline error">${escapeHtml(err.message)}</div>`;
        } finally {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-magnifying-glass"></i> Buscar';
        }
    });

    function renderSearchResults(results) {
        if (results.length === 0) {
            $('searchResults').innerHTML =
                '<div class="empty-inline">Sin resultados. ¿Hay documentos activos y COMPLETED?</div>';
            return;
        }
        $('searchResults').innerHTML = results.map((r, i) => `
            <article class="result-card">
                <header>
                    <span class="rank">#${i + 1}</span>
                    <span class="result-source"><i class="fa-solid fa-file-lines"></i> ${escapeHtml(r.filename)}</span>
                    <span class="chunk-pill">chunk ${Number(r.chunk_index)}</span>
                    <span class="score" title="similitud coseno">${Number(r.similarity_score).toFixed(4)}</span>
                </header>
                <div class="score-bar"><div style="width:${Math.max(0, Math.min(1, r.similarity_score)) * 100}%"></div></div>
                <p class="result-content">${escapeHtml(r.content)}</p>
            </article>`).join('');
    }

    // --- RAG agent ---
    $('agentForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const question = $('agentQuestion').value.trim();
        if (!question) return;
        const payload = { question };
        if ($('agentModel').value) payload.model = $('agentModel').value;

        const btn = $('btnAsk');
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Pensando…';
        const out = $('agentOutput');
        try {
            const data = await apiFetch('/agent/ask', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            out.classList.remove('hidden');
            $('agentModels').textContent = `LLM: ${data.llm_model} · búsqueda: ${data.search_model}`;
            $('agentAnswer').innerHTML = formatAnswer(data.answer);

            $('agentCitations').innerHTML = data.citations.length
                ? data.citations.map((c) =>
                    `<li><i class="fa-solid fa-file-lines"></i> ${escapeHtml(c.filename)} <span class="chunk-pill">chunk ${Number(c.chunk_index)}</span></li>`
                ).join('')
                : '<li class="muted">Sin citas (respuesta directa o sin evidencia en el corpus).</li>';

            $('agentTrace').innerHTML = data.tool_calls.length
                ? data.tool_calls.map((t) =>
                    `<li><code>${escapeHtml(t.tool_name)}</code>(query="${escapeHtml(t.query)}", top_k=${Number(t.top_k)}) → ${Number(t.results_count)} chunk(s)</li>`
                ).join('')
                : '<li class="muted">El agente respondió sin llamar herramientas.</li>';
        } catch (err) {
            out.classList.remove('hidden');
            $('agentModels').textContent = '';
            $('agentAnswer').innerHTML = `<div class="empty-inline error">${escapeHtml(err.message)}</div>`;
            $('agentCitations').innerHTML = '';
            $('agentTrace').innerHTML = '';
        } finally {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-paper-plane"></i> Preguntar';
        }
    });

    // Escape first, then highlight [file, chunk #n] citations and keep line breaks.
    function formatAnswer(answer) {
        return escapeHtml(answer)
            .replace(/\[([^\[\]]+?),\s*chunk\s*#\s*(\d+)\]/gi, '<span class="cite">[$1, chunk #$2]</span>')
            .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
            .replace(/\n/g, '<br>');
    }

    document.addEventListener('visibilitychange', () => {
        if (!document.hidden) fetchJobHistory();
    });

    // --- Init ---
    loadModels();
    fetchJobHistory();
});
