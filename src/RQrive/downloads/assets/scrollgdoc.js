// Use Qt Web Engine to capture Google Docs canvas tiles.
// use preview?rm=minimal&tab=t.0
// Parameters injected by RQrive: source quality and compression quality.
(async () => {
    const sourceQuality = Math.max(20, Math.min(200, Number(window.__RQRIVE_SOURCE_QUALITY) || 100));
    const compressionQuality = Math.max(0.01, Math.min(1.0, (Number(window.__RQRIVE_QUALITY) || 85) / 100.0));
    // Google Docs renders its canvas tiles at the page zoom. 500% is the
    // baseline (100% source quality); the quality control scales 1:1 around it.
    await new Promise(resolve => setTimeout(resolve, 1200));

    function normalizeDigits(str) {
        return String(str || "")
            .replace(/[\u0660-\u0669]/g, ch => String(ch.charCodeAt(0) - 0x0660))
            .replace(/[\u06f0-\u06f9]/g, ch => String(ch.charCodeAt(0) - 0x06f0));
    }

    function readTooltipPageCount() {
        let tooltipEl = document.querySelector('.kix-scrollbarwidget .jfk-tooltip-contentId');
        let raw = tooltipEl ? tooltipEl.textContent : "";
        let cleaned = normalizeDigits(raw).trim();
        let nums = cleaned.match(/\d+/g);
        let parsed = nums && nums.length > 0 ? parseInt(nums[nums.length - 1], 10) : 0;
        return { raw: cleaned, count: Number.isFinite(parsed) && parsed > 0 ? parsed : 0 };
    }

    let pages = 0;
    let scroller = document.querySelector('.kix-appview-editor') || document.querySelector('.companion-collapsible-view-inner');
    if (!scroller) throw Error('Google Docs scroll container not found');
    scroller.scrollTo(0, scroller.scrollHeight);
    scroller.dispatchEvent(new Event('scroll', { bubbles: true }));
    await new Promise(resolve => setTimeout(resolve, 600));
    let bottomInfo = readTooltipPageCount();
    scroller.scrollTo(0, 0);
    scroller.dispatchEvent(new Event('scroll', { bubbles: true }));
    await new Promise(resolve => setTimeout(resolve, 600));
    let topInfo = readTooltipPageCount();
    pages = Math.max(bottomInfo.count, topInfo.count);
    let canvasCount = document.querySelectorAll('canvas.kix-canvas-tile-content').length;
    if (!pages || pages <= 0) {
        // Single-page docs do not always render a scrollbar page-count tooltip.
        // Only promote to 1 page when an actual document canvas is present so
        // permission/error pages still report 0 pages.
        if (canvasCount > 0) {
            pages = 1;
        }
    }
    console.log(`RQRIVE_PAGES_DEBUG:bottom="${bottomInfo.raw}"(${bottomInfo.count}) top="${topInfo.raw}"(${topInfo.count}) canvases=${canvasCount} -> ${pages}`);
    console.log(`RQRIVE_TOTAL_PAGES:${pages}`);
    let savedCanvases = new Set();

    // Helper to load blob images from SVGs
    async function loadBlobImage(url) {
        return new Promise((resolve) => {
            let img = new Image();
            img.crossOrigin = 'anonymous';
            img.onload = () => resolve(img);
            img.onerror = () => resolve(null);
            img.src = url;
        });
    }

    for (let i = 0; i < pages; i++) {
        let targetY = (i / pages) * scroller.scrollHeight;
        scroller.scrollTo(0, targetY);

        await new Promise(resolve => setTimeout(resolve, 600));

        // 1. Get all canvases where style.top is strictly 0 (or near top)
        let allCanvases = Array.from(document.querySelectorAll('canvas.kix-canvas-tile-content'));
        let topCanvases = allCanvases.filter(c => {
            let t = parseFloat(c.style.top) || 0;
            return t === 0;
        });

        // 2. Choose the next "top = 0" canvas that isn't in the saved list
        let matchedCanvas = topCanvases.find(c => !savedCanvases.has(c));
        if (!matchedCanvas) {
            matchedCanvas = topCanvases[i] || allCanvases[0];
            if (!matchedCanvas) continue;
        }
        savedCanvases.add(matchedCanvas);

        // 3. Figure out parent, and partition aunt elements into Elder (before parent) and Younger (after parent)
        let parentEl = matchedCanvas.parentElement;
        if (!parentEl) continue;

        let parentContainer = parentEl.parentElement;
        let allTileContents = parentContainer ? Array.from(parentContainer.querySelectorAll('.kix-canvas-tile-content')) : [parentEl];

        let elderAunts = [];
        let youngerAunts = [];

        allTileContents.forEach(el => {
            if (el === parentEl) return;
            let position = el.compareDocumentPosition(parentEl);
            if (position & Node.DOCUMENT_POSITION_FOLLOWING) {
                elderAunts.push(el);
            } else if (position & Node.DOCUMENT_POSITION_PRECEDING) {
                youngerAunts.push(el);
            }
        });

        // Strict processing sequence: Younger aunts -> Parent -> Elder aunts
        let processingSequence = [
            ...youngerAunts,
            parentEl,
            ...elderAunts
        ];

        // Collect all renderable items (tiles and SVG blob images) across the sequence
        let renderItems = [];

        for (let container of processingSequence) {
            let tiles = Array.from(container.querySelectorAll('canvas.kix-canvas-tile-content'));
            tiles.forEach(tile => {
                renderItems.push({
                    type: 'canvas',
                    element: tile,
                    top: parseFloat(tile.style.top) || 0,
                    left: parseFloat(tile.style.left) || 0,
                    width: parseFloat(tile.style.width) || tile.offsetWidth || tile.width || 800,
                    height: parseFloat(tile.style.height) || tile.offsetHeight || tile.height || 1056
                });
            });

            let svgImages = container.querySelectorAll('svg image');
            for (let imgNode of svgImages) {
                let href = imgNode.getAttribute('href') || imgNode.getAttribute('xlink:href');
                if (href && href.startsWith('blob:')) {
                    let x = parseFloat(imgNode.getAttribute('x')) || 0;
                    let y = parseFloat(imgNode.getAttribute('y')) || 0;
                    let w = parseFloat(imgNode.getAttribute('width')) || 100;
                    let h = parseFloat(imgNode.getAttribute('height')) || 100;

                    let transform = imgNode.getAttribute('transform') || '';
                    let tx = 0, ty = 0;
                    let matrixMatch = transform.match(/matrix\s*\(([^)]+)\)/);
                    if (matrixMatch) {
                        let values = matrixMatch[1].split(',').map(v => parseFloat(v.trim()));
                        if (values.length === 6) {
                            tx = values[4];
                            ty = values[5];
                        }
                    }

                    renderItems.push({
                        type: 'svgImage',
                        url: href,
                        top: y + ty,
                        left: x + tx,
                        width: w,
                        height: h
                    });
                }
            }
        }

        if (renderItems.length === 0) continue;

        // 4. Calculate bounding box covering all items
        let minX = Infinity, minY = Infinity, maxX = 0, maxY = 0;
        renderItems.forEach(item => {
            minX = Math.min(minX, item.left);
            minY = Math.min(minY, item.top);
            maxX = Math.max(maxX, item.left + item.width);
            maxY = Math.max(maxY, item.top + item.height);
        });

        let width = maxX - (minX === Infinity ? 0 : minX) || 800;
        let height = maxY - (minY === Infinity ? 0 : minY) || 1056;

        let offscreen = document.createElement('canvas');
        // Keep the offscreen canvas at the requested source density too.
        // Page zoom makes Docs paint higher-resolution tiles; scaling the
        // stitched output by the same quality ratio prevents that detail from
        // being thrown away when the tiles are assembled.
        let dpr = (window.devicePixelRatio || 1) * (sourceQuality / 100);
        offscreen.width = Math.round(width * dpr);
        offscreen.height = Math.round(height * dpr);
        let ctx = offscreen.getContext('2d');
        ctx.scale(dpr, dpr);

        let originX = minX === Infinity ? 0 : minX;
        let originY = minY === Infinity ? 0 : minY;

        // 5. Draw items in the exact sequence (Younger -> Parent -> Elder)
        for (let item of renderItems) {
            let dx = item.left - originX;
            let dy = item.top - originY;

            if (item.type === 'canvas') {
                ctx.drawImage(item.element, dx, dy, item.width, item.height);
            } else if (item.type === 'svgImage') {
                let loadedImg = await loadBlobImage(item.url);
                if (loadedImg) {
                    ctx.drawImage(loadedImg, dx, dy, item.width, item.height);
                }
            }
        }

        // 6. Save the stitched page using configured compression quality
        let useJpeg = compressionQuality < 0.99;
        let mime = useJpeg ? 'image/jpeg' : 'image/png';
        let ext = useJpeg ? 'jpg' : 'png';
        let link = document.createElement('a');
        link.download = `${document.title.split(" - Google Docs")[0]} - ${i+1}.${ext}`;
        link.href = useJpeg ? offscreen.toDataURL(mime, compressionQuality) : offscreen.toDataURL(mime);
        link.click();

        console.log(`Exported page ${i + 1} of ${pages} (${sourceQuality}% source quality, compression=${Math.round(compressionQuality * 100)}%)`);
    }
    console.log("Export complete!");
})();
