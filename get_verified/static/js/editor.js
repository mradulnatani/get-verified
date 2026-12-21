(function () {
    "use strict";

    const init = window.EDITOR_INITIAL;
    const stage = document.getElementById("canvasStage");
    const mainImage = document.getElementById("mainImage");
    const statusMsg = document.getElementById("statusMsg");
    const openBatchLink = document.getElementById("openBatchLink");

    const fontFamilyMap = {
        sans: '"DejaVu Sans", Arial, sans-serif',
        serif: '"DejaVu Serif", Georgia, serif',
        mono: '"DejaVu Sans Mono", "Courier New", monospace',
    };

    let state = {
        templateId: init.template_id || null,
        image: init.image,
        csv: init.csv,
        columns: init.columns || [],
        sampleRows: init.sample_rows || [],
        totalRows: init.total_rows || 0,
        rowIndex: 0,
        showSample: true,
        placements: structuredClone(init.placements || []),
        selectedId: null,
    };

    const undoStack = [];
    const redoStack = [];
    let dragCtx = null;

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------
    function genId() {
        return "fld_" + Math.random().toString(36).slice(2, 9);
    }

    function setStatus(msg, isError = false) {
        statusMsg.textContent = msg;
        statusMsg.className = "status-msg " + (isError ? "err" : "ok");
    }

    function pushUndo() {
        undoStack.push(JSON.stringify(state.placements));
        if (undoStack.length > 40) undoStack.shift();
        redoStack.length = 0;
        updateHistoryButtons();
    }

    function updateHistoryButtons() {
        document.getElementById("undoBtn").disabled = undoStack.length === 0;
        document.getElementById("redoBtn").disabled = redoStack.length === 0;
    }

    function getScale() {
        const rect = mainImage.getBoundingClientRect();
        if (!mainImage.naturalWidth || !rect.width) return 1;
        return rect.width / mainImage.naturalWidth;
    }

    function getSelected() {
        return state.placements.find((p) => p.id === state.selectedId) || null;
    }

    function displayTextFor(p) {
        if (p.kind === "static") return p.text || "Static Text";
        if (state.showSample && state.sampleRows.length > 0) {
            const row = state.sampleRows[state.rowIndex] || state.sampleRows[0];
            const val = row[p.col];
            return val !== undefined && val !== "" ? val : `[${p.col}]`;
        }
        return `{${p.col}}`;
    }

    function applyAlignTransform(el, align) {
        if (align === "center") el.style.transform = "translateX(-50%)";
        else if (align === "right") el.style.transform = "translateX(-100%)";
        else el.style.transform = "translateX(0)";
    }

    // ------------------------------------------------------------------
    // Rendering
    // ------------------------------------------------------------------
    function renderFields() {
        stage.querySelectorAll(".placed-field").forEach((el) => el.remove());
        const scale = getScale();

        state.placements.forEach((p) => {
            const el = document.createElement("div");
            el.className = "placed-field" + (p.id === state.selectedId ? " selected" : "");
            el.dataset.id = p.id;
            el.textContent = displayTextFor(p);
            el.style.left = (p.x * 100) + "%";
            el.style.top = (p.y * 100) + "%";
            el.style.fontSize = Math.max(6, p.font_size * scale) + "px";
            el.style.color = p.color || "#000000";
            el.style.fontFamily = fontFamilyMap[p.font_family] || fontFamilyMap.sans;
            el.style.fontWeight = p.bold ? "700" : "400";
            el.style.fontStyle = p.italic ? "italic" : "normal";
            applyAlignTransform(el, p.align);

            el.addEventListener("mousedown", (e) => {
                if (e.button !== 0) return;
                e.preventDefault();
                e.stopPropagation();
                state.selectedId = p.id;
                updateInspector();
                renderFields();

                const rect = mainImage.getBoundingClientRect();
                dragCtx = {
                    id: p.id,
                    startX: e.clientX,
                    startY: e.clientY,
                    origX: p.x,
                    origY: p.y,
                    imgW: rect.width,
                    imgH: rect.height,
                    moved: false,
                };
            });

            stage.appendChild(el);
        });
    }

    function updateInspector() {
        const hint = document.getElementById("noSelectionHint");
        const controls = document.getElementById("inspectorControls");
        const sel = getSelected();

        if (!sel) {
            hint.style.display = "block";
            controls.style.display = "none";
            return;
        }
        hint.style.display = "none";
        controls.style.display = "block";

        const staticGroup = document.getElementById("staticTextGroup");
        staticGroup.style.display = sel.kind === "static" ? "block" : "none";
        if (sel.kind === "static") {
            document.getElementById("staticTextInput").value = sel.text || "";
        }

        document.getElementById("fontSize").value = sel.font_size;
        document.getElementById("fontColor").value = sel.color.startsWith("#") ? sel.color : "#000000";
        document.getElementById("fontFamily").value = sel.font_family || "sans";
        document.getElementById("boldBtn").classList.toggle("active", !!sel.bold);
        document.getElementById("italicBtn").classList.toggle("active", !!sel.italic);

        document.querySelectorAll("[data-align]").forEach((btn) => {
            btn.classList.toggle("active", btn.dataset.align === (sel.align || "left"));
        });
    }

    function updateRowLabel() {
        const total = state.sampleRows.length || state.totalRows || 0;
        document.getElementById("rowLabel").textContent =
            total > 0 ? `Row ${state.rowIndex + 1} / ${total}` : "No rows";
    }

    // ------------------------------------------------------------------
    // Drag & drop (single document-level listeners — no memory leak)
    // ------------------------------------------------------------------
    document.addEventListener("mousemove", (e) => {
        if (!dragCtx) return;
        const p = state.placements.find((item) => item.id === dragCtx.id);
        if (!p) return;

        if (!dragCtx.moved) {
            pushUndo();
            dragCtx.moved = true;
        }

        const dx = (e.clientX - dragCtx.startX) / dragCtx.imgW;
        const dy = (e.clientY - dragCtx.startY) / dragCtx.imgH;
        p.x = Math.max(0, Math.min(1, dragCtx.origX + dx));
        p.y = Math.max(0, Math.min(1, dragCtx.origY + dy));

        const el = stage.querySelector(`.placed-field[data-id="${p.id}"]`);
        if (el) {
            el.style.left = (p.x * 100) + "%";
            el.style.top = (p.y * 100) + "%";
        }
    });

    document.addEventListener("mouseup", () => {
        dragCtx = null;
    });

    // Click empty canvas to deselect
    mainImage.addEventListener("click", () => {
        state.selectedId = null;
        updateInspector();
        renderFields();
    });

    // Drag CSV column tags onto stage
    document.querySelectorAll(".var-tag").forEach((tag) => {
        tag.addEventListener("dragstart", (e) => {
            e.dataTransfer.setData("text/plain", tag.dataset.col);
        });
    });

    stage.addEventListener("dragover", (e) => e.preventDefault());
    stage.addEventListener("drop", (e) => {
        e.preventDefault();
        const col = e.dataTransfer.getData("text/plain");
        if (!col) return;

        const rect = mainImage.getBoundingClientRect();
        const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
        const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));

        pushUndo();
        const defaultSize = Math.max(18, Math.round((mainImage.naturalHeight || 800) * 0.045));
        const field = {
            id: genId(),
            kind: "column",
            col: col,
            text: "",
            x: nx,
            y: ny,
            font_size: parseInt(document.getElementById("fontSize").value, 10) || defaultSize,
            color: document.getElementById("fontColor").value || "#000000",
            align: "left",
            font_family: document.getElementById("fontFamily").value || "sans",
            bold: true,
            italic: false,
        };
        state.placements.push(field);
        state.selectedId = field.id;
        updateInspector();
        renderFields();
    });

    // ------------------------------------------------------------------
    // Sidebar controls
    // ------------------------------------------------------------------
    document.getElementById("addStaticBtn").addEventListener("click", () => {
        pushUndo();
        const field = {
            id: genId(),
            kind: "static",
            col: "",
            text: "Custom Text",
            x: 0.5,
            y: 0.5,
            font_size: Math.max(18, Math.round((mainImage.naturalHeight || 800) * 0.04)),
            color: "#000000",
            align: "center",
            font_family: "sans",
            bold: false,
            italic: false,
        };
        state.placements.push(field);
        state.selectedId = field.id;
        updateInspector();
        renderFields();
    });

    document.getElementById("staticTextInput").addEventListener("input", (e) => {
        const sel = getSelected();
        if (!sel || sel.kind !== "static") return;
        sel.text = e.target.value;
        const el = stage.querySelector(`.placed-field[data-id="${sel.id}"]`);
        if (el) el.textContent = displayTextFor(sel);
    });

    document.getElementById("fontSize").addEventListener("input", (e) => {
        const sel = getSelected();
        if (!sel) return;
        const val = Math.max(6, Math.min(400, parseInt(e.target.value, 10) || 32));
        sel.font_size = val;
        const el = stage.querySelector(`.placed-field[data-id="${sel.id}"]`);
        if (el) el.style.fontSize = Math.max(6, val * getScale()) + "px";
    });

    document.getElementById("fontColor").addEventListener("input", (e) => {
        const sel = getSelected();
        if (!sel) return;
        sel.color = e.target.value;
        const el = stage.querySelector(`.placed-field[data-id="${sel.id}"]`);
        if (el) el.style.color = sel.color;
    });

    document.getElementById("fontFamily").addEventListener("change", (e) => {
        const sel = getSelected();
        if (!sel) return;
        pushUndo();
        sel.font_family = e.target.value;
        renderFields();
    });

    document.getElementById("boldBtn").addEventListener("click", () => {
        const sel = getSelected();
        if (!sel) return;
        pushUndo();
        sel.bold = !sel.bold;
        updateInspector();
        renderFields();
    });

    document.getElementById("italicBtn").addEventListener("click", () => {
        const sel = getSelected();
        if (!sel) return;
        pushUndo();
        sel.italic = !sel.italic;
        updateInspector();
        renderFields();
    });

    document.querySelectorAll("[data-align]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const sel = getSelected();
            if (!sel) return;
            pushUndo();
            sel.align = btn.dataset.align;
            updateInspector();
            renderFields();
        });
    });

    document.getElementById("deleteFieldBtn").addEventListener("click", () => {
        if (!state.selectedId) return;
        pushUndo();
        state.placements = state.placements.filter((p) => p.id !== state.selectedId);
        state.selectedId = null;
        updateInspector();
        renderFields();
    });

    // Keyboard shortcuts: Delete, Arrow nudging, Undo/Redo
    document.addEventListener("keydown", (e) => {
        const tag = (e.target.tagName || "").toLowerCase();
        if (tag === "input" || tag === "textarea" || tag === "select") return;

        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
            e.preventDefault();
            if (e.shiftKey) redo();
            else undo();
            return;
        }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
            e.preventDefault();
            redo();
            return;
        }

        const sel = getSelected();
        if (!sel) return;

        if (e.key === "Delete" || e.key === "Backspace") {
            e.preventDefault();
            pushUndo();
            state.placements = state.placements.filter((p) => p.id !== sel.id);
            state.selectedId = null;
            updateInspector();
            renderFields();
            return;
        }

        const stepPx = e.shiftKey ? 10 : 1;
        const dx = stepPx / (mainImage.naturalWidth || 1000);
        const dy = stepPx / (mainImage.naturalHeight || 700);
        if (e.key === "ArrowLeft") { sel.x = Math.max(0, sel.x - dx); e.preventDefault(); renderFields(); }
        else if (e.key === "ArrowRight") { sel.x = Math.min(1, sel.x + dx); e.preventDefault(); renderFields(); }
        else if (e.key === "ArrowUp") { sel.y = Math.max(0, sel.y - dy); e.preventDefault(); renderFields(); }
        else if (e.key === "ArrowDown") { sel.y = Math.min(1, sel.y + dy); e.preventDefault(); renderFields(); }
    });

    function undo() {
        if (!undoStack.length) return;
        redoStack.push(JSON.stringify(state.placements));
        state.placements = JSON.parse(undoStack.pop());
        if (!getSelected()) state.selectedId = null;
        updateHistoryButtons();
        updateInspector();
        renderFields();
    }

    function redo() {
        if (!redoStack.length) return;
        undoStack.push(JSON.stringify(state.placements));
        state.placements = JSON.parse(redoStack.pop());
        if (!getSelected()) state.selectedId = null;
        updateHistoryButtons();
        updateInspector();
        renderFields();
    }

    document.getElementById("undoBtn").addEventListener("click", undo);
    document.getElementById("redoBtn").addEventListener("click", redo);

    // Sample data toggle & row stepper
    document.getElementById("showSampleToggle").addEventListener("change", (e) => {
        state.showSample = e.target.checked;
        renderFields();
    });

    document.getElementById("prevRowBtn").addEventListener("click", () => {
        if (!state.sampleRows.length) return;
        state.rowIndex = (state.rowIndex - 1 + state.sampleRows.length) % state.sampleRows.length;
        updateRowLabel();
        renderFields();
    });

    document.getElementById("nextRowBtn").addEventListener("click", () => {
        if (!state.sampleRows.length) return;
        state.rowIndex = (state.rowIndex + 1) % state.sampleRows.length;
        updateRowLabel();
        renderFields();
    });

    // Switch CSV cleanly (reload editor preserving template ID if saved)
    document.getElementById("csvSelect").addEventListener("change", (e) => {
        const params = new URLSearchParams();
        if (state.templateId) params.set("template", state.templateId);
        params.set("image", state.image);
        params.set("csv", e.target.value);
        window.location.href = "/editor?" + params.toString();
    });

    // ------------------------------------------------------------------
    // API Actions: Save, Generate Batch, Exact Server Preview
    // ------------------------------------------------------------------
    async function saveTemplate() {
        const name = document.getElementById("templateName").value.trim() || state.image;
        const payload = {
            name: name,
            image: state.image,
            csv: state.csv,
            placements: state.placements,
        };
        const url = state.templateId ? `/api/templates/${encodeURIComponent(state.templateId)}` : "/api/templates";
        const method = state.templateId ? "PUT" : "POST";

        const res = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok || data.status !== "ok") {
            throw new Error(data.message || "Could not save template.");
        }
        state.templateId = data.template.id;
        setStatus(`Saved template "${data.template.name}".`);
        return data.template;
    }

    document.getElementById("saveBtn").addEventListener("click", async () => {
        try {
            await saveTemplate();
        } catch (err) {
            setStatus(err.message, true);
        }
    });

    document.getElementById("generateBtn").addEventListener("click", async () => {
        const btn = document.getElementById("generateBtn");
        btn.disabled = true;
        try {
            setStatus("Saving template...");
            await saveTemplate();
            setStatus("Generating batch...");

            const outputFormat = document.getElementById("outputFormat").value;
            const res = await fetch("/api/batches", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    template_id: state.templateId,
                    csv: state.csv,
                    output_format: outputFormat,
                }),
            });
            const data = await res.json();
            if (!res.ok || data.status !== "ok") {
                throw new Error(data.message || "Batch generation failed.");
            }
            setStatus(`Generated ${data.count} certificate(s)!`);
            openBatchLink.href = data.preview_url;
            openBatchLink.style.display = "inline-flex";
        } catch (err) {
            setStatus(err.message, true);
        } finally {
            btn.disabled = false;
        }
    });

    // Server-side Pillow preview modal
    const modal = document.getElementById("previewModal");
    const previewImg = document.getElementById("serverPreviewImg");
    let lastPreviewUrl = null;

    document.getElementById("serverPreviewBtn").addEventListener("click", async () => {
        try {
            setStatus("Rendering exact preview...");
            const res = await fetch("/api/preview-row", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    image: state.image,
                    csv: state.csv,
                    row_index: state.rowIndex,
                    placements: state.placements,
                }),
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.message || "Preview failed.");
            }
            const blob = await res.blob();
            if (lastPreviewUrl) URL.revokeObjectURL(lastPreviewUrl);
            lastPreviewUrl = URL.createObjectURL(blob);
            previewImg.src = lastPreviewUrl;
            modal.classList.add("open");
            setStatus("Preview ready.");
        } catch (err) {
            setStatus(err.message, true);
        }
    });

    document.getElementById("closeModalBtn").addEventListener("click", () => modal.classList.remove("open"));
    modal.addEventListener("click", (e) => {
        if (e.target === modal) modal.classList.remove("open");
    });

    // Re-scale overlays accurately whenever image finishes loading or window resizes
    if (mainImage.complete) {
        renderFields();
    } else {
        mainImage.addEventListener("load", renderFields);
    }
    if (typeof ResizeObserver !== "undefined") {
        new ResizeObserver(() => renderFields()).observe(mainImage);
    }
    window.addEventListener("resize", renderFields);

    updateRowLabel();
    updateInspector();
    updateHistoryButtons();
})();
