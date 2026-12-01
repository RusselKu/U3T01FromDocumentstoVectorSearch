document.addEventListener('DOMContentLoaded', () => {
    const API = '/api/v1';
    const $ = (id) => document.getElementById(id);

    // --- State ---
    let selectedFile = null;
    let currentJobId = null;
    let pollInterval = null;
    let historyTimer = null;
    let startTime = null;
    let modelsByKey = {};
    let allJobs = [];
    let activeFilter = 'all';
    let currentView = 'search';

    const VIEW_META = {
        search: { title: 'Búsqueda Vectorial', pill: 'pgvector · similitud coseno' },
        agent: { title: 'Agente RAG', pill: 'tool calling · citas verificadas' },
        documents: { title: 'Documentos', pill: 'ingesta asíncrona · ciclo de vida' },
    };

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
        toastTimer = setTimeout(() => toast.classList.add('hidden'), 4200);
    }

    function formatSize(bytes) {
        if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
        return `${(bytes / 1024).toFixed(1)} KB`;
    }

    // --- Navigation (3 focused views) ---
    function switchView(view) {
        if (!VIEW_META[view]) return;
        currentView = view;
        document.querySelectorAll('.nav-item').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.view === view);
        });
        document.querySelectorAll('.view').forEach((sec) => {
            sec.classList.toggle('hidden', sec.id !== `view-${view}`);
            sec.classList.toggle('active', sec.id === `view-${view}`);
        });
        $('topbarTitle').textContent = VIEW_META[view].title;
        $('topbarPill').textContent = VIEW_META[view].pill;
        $('sidebar').classList.remove('open');
    }

    document.querySelectorAll('.nav-item').forEach((btn) => {
        btn.addEventListener('click', () => switchView(btn.dataset.view));
    });

    $('btnToggleSidebar').addEventListener('click', () => {
        $('sidebar').classList.toggle('open');
    });

    $('btnQuickUpload').addEventListener('click', () => {
        switchView('documents');
        $('uploadPanel').classList.remove('hidden');
    });

    $('btnCloseUpload').addEventListener('click', () => {
        $('uploadPanel').classList.add('hidden');
    });

    // Keyboard shortcuts: "/" focuses search, "Escape" closes drawer
    document.addEventListener('keydown', (e) => {
        const tag = (e.target.tagName || '').toLowerCase();
        if (e.key === 'Escape') {
            closeDrawer();
            $('sidebar').classList.remove('open');
            return;
        }
        if (e.key === '/' && tag !== 'input' && tag !== 'textarea' && tag !== 'select') {
            e.preventDefault();
            switchView('search');
            $('searchQuery').focus();
        }
    });

    // --- Upload & Drag-and-Drop ---
    const dropZone = $('dropZone');
    const fileInput = $('fileInput');
    const fileInfo = $('fileInfo');
    const btnUpload = $('btnUpload');

    dropZone.addEventListener('click', (e) => {
        if (e.target.closest('button')) return;
        fileInput.click();
    });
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
        $('fileSizeDisplay').textContent = formatSize(file.size);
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

    btnUpload.addEventListener('click', async (e) => {
        e.stopPropagation();
        if (!selectedFile) return;
        const formData = new FormData();
        formData.append('file', selectedFile);

        btnUpload.disabled = true;
        btnUpload.textContent = 'Subiendo…';
        try {
            const data = await apiFetch('/documents/upload', { method: 'POST', body: formData });
            currentJobId = data.job_id;
            showJobStrip(data);
            startPollingStatus(currentJobId);
            resetFileSelection();
            fetchJobHistory();
            showToast(`"${data.filename}" encolado para procesamiento.`, 'ok');
        } catch (err) {
            showToast(`Error al subir: ${err.message}`, 'error');
            btnUpload.disabled = false;
        } finally {
            btnUpload.textContent = 'Procesar';
        }
    });

    function showJobStrip(job) {
        $('statusCard').classList.remove('hidden');
        $('jobIdText').textContent = job.job_id;
        $('fileFormatBadge').textContent = (job.file_format || '-').toUpperCase();
        $('chunkCountText').textContent = job.chunk_count ?? 0;
        const badge = $('jobStatusBadge');
        badge.className = `status-pill pill-${job.status.toLowerCase()}`;
        badge.textContent = job.status;
        $('progressBar').style.width = `${job.progress_percent ?? 5}%`;
        $('statusMessageText').textContent = job.status_message || '';
        startTime = Date.now();
    }

    function startPollingStatus(jobId) {
        if (pollInterval) clearInterval(pollInterval);
        pollInterval = setInterval(async () => {
            if (document.hidden) return;
            try {
                const job = await apiFetch(`/jobs/${jobId}`);
                const badge = $('jobStatusBadge');
                badge.className = `status-pill pill-${job.status.toLowerCase()}`;
                badge.textContent = job.status;
                $('progressBar').style.width = `${job.progress_percent}%`;
                $('statusMessageText').textContent = job.status_message;
                $('chunkCountText').textContent = job.chunk_count;
                if (startTime) $('timeElapsed').textContent = `${((Date.now() - startTime) / 1000).toFixed(1)}s`;

                if (job.status === 'COMPLETED' || job.status === 'FAILED') {
                    clearInterval(pollInterval);
                    if (job.processing_duration_sec) {
                        $('timeElapsed').textContent = `${job.processing_duration_sec}s`;
                    }
                    if (job.status === 'FAILED') {
                        $('statusMessageText').textContent = `Error: ${job.error_message || 'Fallo en procesamiento'}`;
                    }
                    fetchJobHistory();
                }
            } catch (err) {
                clearInterval(pollInterval);
                $('statusMessageText').textContent = err.message;
            }
        }, 1200);
    }

    // --- Slide-over Document Inspector Drawer ---
    async function openDocumentDrawer(jobId) {
        currentJobId = jobId;
        const job = allJobs.find((j) => j.job_id === jobId);
        $('drawerFilename').textContent = job ? job.filename : 'Documento';
        $('drawerJobMeta').textContent = job
            ? `${job.file_format.toUpperCase()} · ${formatSize(job.file_size_bytes)} · ${job.job_id.slice(0, 8)}`
            : jobId;
        $('extractedTextarea').value = 'Cargando texto extraído…';
        $('drawerBackdrop').classList.remove('hidden');
        $('docDrawer').classList.remove('hidden');

        try {
            const data = await apiFetch(`/jobs/${jobId}/result`);
            const meta = data.extracted_metadata || {};
            $('metaWords').textContent = meta.word_count ?? 0;
            $('metaLang').textContent = (meta.detected_language || '-').toUpperCase();
            $('metaReadTime').textContent = `${meta.estimated_reading_time_min || 0}m`;
            $('metaChunks').textContent = data.chunk_count ?? 0;
            $('extractedTextarea').value = data.extracted_text || data.error_message || 'Sin texto extraído.';
        } catch (err) {
            $('extractedTextarea').value = `No disponible: ${err.message}`;
        }
    }

    function closeDrawer() {
        $('drawerBackdrop').classList.add('hidden');
        $('docDrawer').classList.add('hidden');
    }

    $('btnCloseDrawer').addEventListener('click', closeDrawer);
    $('drawerBackdrop').addEventListener('click', closeDrawer);

    $('btnCopyText').addEventListener('click', () => {
        navigator.clipboard.writeText($('extractedTextarea').value);
        $('btnCopyText').textContent = 'Copiado';
        setTimeout(() => { $('btnCopyText').textContent = 'Copiar'; }, 1800);
    });

    $('btnDownloadText').addEventListener('click', () => {
        const blob = new Blob([$('extractedTextarea').value], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${$('drawerFilename').textContent || 'documento'}.txt`;
        a.click();
        URL.revokeObjectURL(url);
    });

    // --- Documents Registry + Filters + Lifecycle ---
    async function fetchJobHistory() {
        try {
            const data = await apiFetch('/jobs?limit=100');
            allJobs = data.jobs || [];
            updateCorpusStats(data.total, allJobs);
            renderFilteredTable();

            clearTimeout(historyTimer);
            if (allJobs.some((j) => j.status === 'PENDING' || j.status === 'PROCESSING')) {
                historyTimer = setTimeout(() => {
                    if (!document.hidden) fetchJobHistory();
                }, 3000);
            }
        } catch (err) {
            $('historyTableBody').innerHTML =
                `<tr><td colspan="5" class="text-center text-muted py-6">Error al cargar: ${escapeHtml(err.message)}</td></tr>`;
        }
    }

    function updateCorpusStats(total, jobs) {
        const activeJobs = jobs.filter((j) => j.is_active && j.status === 'COMPLETED');
        const activeChunks = activeJobs.reduce((acc, j) => acc + (Number(j.chunk_count) || 0), 0);
        $('sidebarDocCount').textContent = total;
        $('statActive').textContent = `${activeJobs.length} / ${total}`;
        $('statChunks').textContent = activeChunks;
        $('statVectors').textContent = activeChunks * 3;
    }

    function renderFilteredTable() {
        const q = ($('docFilterInput').value || '').trim().toLowerCase();
        const filtered = allJobs.filter((j) => {
            if (activeFilter === 'active' && !j.is_active) return false;
            if (activeFilter === 'inactive' && j.is_active) return false;
            if (q && !j.filename.toLowerCase().includes(q)) return false;
            return true;
        });

        $('historyFooter').textContent = `${filtered.length} de ${allJobs.length} documento(s)`;
        const tbody = $('historyTableBody');

        if (filtered.length === 0) {
            tbody.innerHTML = '<tr><td colspan="5" class="text-center text-muted py-6">No hay documentos que coincidan con el filtro.</td></tr>';
            return;
        }

        tbody.innerHTML = filtered.map((j) => {
            const id = escapeHtml(j.job_id);
            const statusLower = j.status.toLowerCase();
            let statusHtml = '';
            if (j.status === 'COMPLETED') {
                statusHtml = '<span class="status-cell"><span class="status-dot dot-ok"></span>Completado</span>';
            } else if (j.status === 'FAILED') {
                statusHtml = '<span class="status-cell"><span class="status-dot dot-err"></span>Fallido</span>';
            } else {
                const pct = Number(j.progress_percent) || 0;
                statusHtml = `<span class="status-cell"><span class="inline-bar"><div style="width:${pct}%"></div></span><span class="mono text-xs">${pct}%</span></span>`;
            }

            return `
            <tr class="${j.is_active ? '' : 'row-inactive'}" data-status="${escapeHtml(statusLower)}">
                <td>
                    <div class="doc-cell">
                        <span class="doc-name" title="${escapeHtml(j.filename)}">${escapeHtml(j.filename)}</span>
                        <span class="doc-sub">${escapeHtml(j.file_format.toUpperCase())} · ${formatSize(j.file_size_bytes)} · ${id.slice(0, 8)}</span>
                    </div>
                </td>
                <td>${statusHtml}</td>
                <td class="num mono">${Number(j.chunk_count) || 0}</td>
                <td class="col-toggle">
                    <label class="switch-wrap">
                        <button type="button" class="switch" role="switch" aria-checked="${j.is_active ? 'true' : 'false'}" data-action="${j.is_active ? 'deactivate' : 'activate'}" data-id="${id}" aria-label="${j.is_active ? 'Desactivar' : 'Reactivar'} ${escapeHtml(j.filename)}"></button>
                        <span>${j.is_active ? 'Activo' : 'Inactivo'}</span>
                    </label>
                </td>
                <td class="col-actions">
                    <button type="button" class="btn btn-secondary btn-xs" data-action="view" data-id="${id}">Ver</button>
                    <button type="button" class="btn btn-danger-ghost btn-xs" data-action="delete" data-id="${id}" data-name="${escapeHtml(j.filename)}" title="Eliminar documento">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>
                    </button>
                </td>
            </tr>`;
        }).join('');
    }

    $('docFilterInput').addEventListener('input', renderFilteredTable);
    $('docFilterState').addEventListener('click', (e) => {
        const btn = e.target.closest('button[data-filter]');
        if (!btn) return;
        activeFilter = btn.dataset.filter;
        $('docFilterState').querySelectorAll('.seg-btn').forEach((b) => b.classList.toggle('active', b === btn));
        renderFilteredTable();
    });

    $('historyTableBody').addEventListener('click', async (e) => {
        const btn = e.target.closest('button[data-action]');
        if (!btn) return;
        const { action, id, name } = btn.dataset;

        if (action === 'view') {
            openDocumentDrawer(id);
            return;
        }

        if (action === 'delete') {
            const ok = window.confirm(
                `¿Eliminar "${name}"?\n\nSe borrarán el documento, sus chunks, sus embeddings (3 modelos) y el archivo en storage.`
            );
            if (!ok) return;
        }

        btn.disabled = true;
        try {
            const result = action === 'delete'
                ? await apiFetch(`/documents/${id}`, { method: 'DELETE' })
                : await apiFetch(`/documents/${id}/${action}`, { method: 'PATCH' });
            showToast(result.message, 'ok');
            if (action === 'delete' && currentJobId === id) closeDrawer();
            fetchJobHistory();
        } catch (err) {
            showToast(`Error: ${err.message}`, 'error');
            btn.disabled = false;
        }
    });

    $('btnRefreshHistory').addEventListener('click', fetchJobHistory);

    // --- Models (Segmented Control + Agent Select) ---
    async function loadModels() {
        try {
            const models = await apiFetch('/models');
            modelsByKey = Object.fromEntries(models.map((m) => [m.key, m]));

            const selectOptions = models.map((m) =>
                `<option value="${escapeHtml(m.key)}">${escapeHtml(m.key)} (${escapeHtml(m.dimension)}d)</option>`
            ).join('');
            $('searchModel').innerHTML = selectOptions;
            $('agentModel').insertAdjacentHTML('beforeend', selectOptions);

            const defaultKey = modelsByKey.e5 ? 'e5' : (models[0]?.key || '');
            $('searchModel').value = defaultKey;

            const labels = { u2t02: 'U2T02', symmetric: 'MiniLM', e5: 'E5' };
            $('searchModelSegmented').innerHTML = models.map((m) => `
                <button type="button" class="seg-btn ${m.key === defaultKey ? 'active' : ''}" data-model="${escapeHtml(m.key)}" role="radio" aria-checked="${m.key === defaultKey ? 'true' : 'false'}">
                    ${escapeHtml(labels[m.key] || m.key)} <span class="mono text-muted">${escapeHtml(m.dimension)}d</span>
                </button>
            `).join('');

            renderModelInfo();
        } catch (err) {
            $('modelInfo').textContent = `No se pudieron cargar los modelos: ${err.message}`;
        }
    }

    $('searchModelSegmented').addEventListener('click', (e) => {
        const btn = e.target.closest('button[data-model]');
        if (!btn) return;
        const key = btn.dataset.model;
        $('searchModel').value = key;
        $('searchModelSegmented').querySelectorAll('.seg-btn').forEach((b) => {
            const isSel = b === btn;
            b.classList.toggle('active', isSel);
            b.setAttribute('aria-checked', isSel ? 'true' : 'false');
        });
        renderModelInfo();
    });

    function renderModelInfo() {
        const m = modelsByKey[$('searchModel').value];
        if (!m) return;
        $('modelInfo').innerHTML =
            `<code>${escapeHtml(m.repo_id)}</code> · ${m.is_asymmetric ? 'asimétrico (query:/passage:)' : 'simétrico'} · ${escapeHtml(m.description)}`;
    }

    // --- Semantic Search ---
    $('searchForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const query = $('searchQuery').value.trim();
        if (!query) return;
        const model = $('searchModel').value;
        const topK = parseInt($('searchTopK').value, 10) || 5;

        const btn = $('btnSearch');
        btn.disabled = true;
        btn.textContent = 'Buscando…';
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
                `<span><strong>${data.total_results}</strong> resultado(s)</span> · <code>${escapeHtml(data.model_repo_id)}</code> · <span class="mono">${ms} ms</span>`;
            renderSearchResults(data.results);
        } catch (err) {
            $('searchMeta').classList.add('hidden');
            $('searchResults').innerHTML = `<div class="empty-minimal error">${escapeHtml(err.message)}</div>`;
        } finally {
            btn.disabled = false;
            btn.textContent = 'Buscar';
        }
    });

    function renderSearchResults(results) {
        if (results.length === 0) {
            $('searchResults').innerHTML =
                '<div class="empty-minimal"><p>Sin resultados. Verifica que existan documentos activos y completados.</p></div>';
            return;
        }

        $('searchResults').innerHTML = results.map((r, i) => {
            const pct = Math.max(0, Math.min(1, r.similarity_score)) * 100;
            const isLong = (r.content || '').length > 280;
            return `
            <article class="result-card">
                <header class="result-head">
                    <span class="rank-num">#${i + 1}</span>
                    <span class="result-source">${escapeHtml(r.filename)}</span>
                    <span class="chunk-pill">chunk #${Number(r.chunk_index)}</span>
                    <span class="score-val" title="Similitud coseno">${Number(r.similarity_score).toFixed(4)}</span>
                </header>
                <div class="score-bar"><div style="width:${pct}%"></div></div>
                <p class="result-content ${isLong ? 'clamped' : ''}">${escapeHtml(r.content)}</p>
                ${isLong ? '<button type="button" class="btn-expand">Mostrar completo</button>' : ''}
            </article>`;
        }).join('');
    }

    $('searchResults').addEventListener('click', (e) => {
        const btn = e.target.closest('.btn-expand');
        if (!btn) return;
        const p = btn.previousElementSibling;
        const collapsed = p.classList.toggle('clamped');
        btn.textContent = collapsed ? 'Mostrar completo' : 'Mostrar menos';
    });

    // --- RAG Agent ---
    $('agentForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const question = $('agentQuestion').value.trim();
        if (!question) return;
        const payload = { question };
        if ($('agentModel').value) payload.model = $('agentModel').value;

        const btn = $('btnAsk');
        btn.disabled = true;
        btn.textContent = 'Pensando…';
        $('agentEmpty').classList.add('hidden');
        const out = $('agentOutput');
        const evidenceGrid = $('agentEvidenceGrid');

        try {
            const data = await apiFetch('/agent/ask', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            out.classList.remove('hidden');
            evidenceGrid.classList.remove('hidden');
            $('agentModels').textContent = `${data.llm_model} · ${data.search_model}`;
            $('agentAnswer').innerHTML = formatAnswer(data.answer);

            $('agentCitations').innerHTML = data.citations.length
                ? data.citations.map((c) =>
                    `<li><span>${escapeHtml(c.filename)}</span> <span class="chunk-pill">chunk #${Number(c.chunk_index)}</span></li>`
                ).join('')
                : '<li class="text-muted">Sin citas (respuesta directa o sin evidencia en el corpus).</li>';

            $('agentTrace').innerHTML = data.tool_calls.length
                ? data.tool_calls.map((t) =>
                    `<li><code>${escapeHtml(t.tool_name)}</code>("${escapeHtml(t.query)}", top_k=${Number(t.top_k)}) → ${Number(t.results_count)} chunk(s)</li>`
                ).join('')
                : '<li class="text-muted">Respondió sin invocar herramientas.</li>';
        } catch (err) {
            out.classList.remove('hidden');
            evidenceGrid.classList.add('hidden');
            $('agentModels').textContent = '';
            $('agentAnswer').innerHTML = `<div class="empty-minimal error">${escapeHtml(err.message)}</div>`;
        } finally {
            btn.disabled = false;
            btn.textContent = 'Preguntar';
        }
    });

    function formatAnswer(answer) {
        return escapeHtml(answer)
            .replace(/\[([^\[\]]+?),\s*chunk\s*#\s*(\d+)\]/gi, '<span class="cite">[$1, chunk #$2]</span>')
            .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
            .replace(/\n/g, '<br>');
    }

    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && currentView === 'documents') fetchJobHistory();
    });

    // --- Init ---
    loadModels();
    fetchJobHistory();
});
