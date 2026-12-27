(() => {
  const slug = document.body.dataset.tenantSlug;
  const api = `/t/${encodeURIComponent(slug)}/api/properties`;
  const body = document.getElementById('propertiesBody');
  const modal = document.getElementById('propertyModal');
  const form = document.getElementById('propertyForm');
  const formError = document.getElementById('formError');
  let searchTimer;

  const propertySubtypes = {
    RESIDENTIAL: ['Apartment', 'Villa', 'Townhouse', 'Penthouse', 'Residential Plot', 'Other'],
    COMMERCIAL: ['Office', 'Retail', 'Shop', 'Warehouse', 'Commercial Building', 'Commercial Plot', 'Land', 'Other Commercial']
  };

  const fields = ['reference_number','title','purpose','property_type','area','community','building','status','bedrooms','bathrooms','price','currency','size','size_unit','furnishing','agent_phone','latitude','longitude','description'];

  function esc(value) {
    return String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
  }

  function categoryForPropertySubtype(value) {
    const subtype = String(value || '').trim().toLowerCase();
    if (propertySubtypes.COMMERCIAL.some(item => item.toLowerCase() === subtype) || subtype === 'land' || subtype === 'office') {
      return 'COMMERCIAL';
    }
    return 'RESIDENTIAL';
  }

  function populatePropertySubtypes(selectedValue = '') {
    const category = document.getElementById('propertyCategory')?.value || 'RESIDENTIAL';
    const select = document.getElementById('property_type');
    if (!select) return;

    const choices = propertySubtypes[category] || propertySubtypes.RESIDENTIAL;
    const selected = String(selectedValue || '').trim();
    const matchingChoice = choices.find(item => item.toLowerCase() === selected.toLowerCase());
    const options = ['<option value="">Select a subtype</option>', ...choices.map(item => `<option value="${esc(item)}">${esc(item)}</option>`)];
    if (selected && !matchingChoice) options.push(`<option value="${esc(selected)}">${esc(selected)}</option>`);
    select.innerHTML = options.join('');
    select.value = matchingChoice || selected || '';
  }

  function money(row) {
    if (row.price == null) return '—';
    return `${esc(row.currency || 'AED')} ${Number(row.price).toLocaleString(undefined,{maximumFractionDigits:0})}`;
  }

  function formatDecimal(value) {
    if (value == null || value === '') return '—';
    const num = Number(value);
    if (Number.isNaN(num)) return niceText(value);
    return Number.isInteger(num) ? String(num) : num.toFixed(1).replace(/\.0$/, '');
  }

  function fullLocation(row) {
    return [row.community, row.building].filter(Boolean).map(esc).join(' · ') || '—';
  }
  function formatUploadedAt(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '—' : esc(date.toLocaleString());
  }
  function statusClass(status) { return `property-status ${String(status||'').toLowerCase()}`; }
  function showMessage(text, type='info') {
    const box=document.getElementById('propertiesMessage'); box.hidden=false; box.className=`inline-message ${type}`; box.textContent=text;
    setTimeout(()=>{ box.hidden=true; }, 3500);
  }
  function setStats(stats={}) {
    document.getElementById('statTotal').textContent=stats.total ?? 0;
    document.getElementById('statActive').textContent=stats.active ?? 0;
    document.getElementById('statDraft').textContent=stats.draft ?? 0;
    document.getElementById('statClosed').textContent=stats.closed ?? 0;
  }

  function niceText(value, fallback='—') {
    const clean = String(value ?? '').trim();
    return clean ? esc(clean) : fallback;
  }

  function displayPurpose(value) {
    const code = String(value || '').toUpperCase();
    if (code === 'SALE') return 'For sale';
    if (code === 'RENT') return 'For rent';
    return niceText(value);
  }

  function populateUploaderFilter(uploaders = []) {
    const select = document.getElementById('uploaderFilter');
    if (!select) return;
    const current = select.value;
    select.innerHTML = '<option value="">All uploaders</option>' + uploaders.map(item => `<option value="${esc(item.name)}">${esc(item.name || 'Unknown')}</option>`).join('');
    if (current && uploaders.some(item => String(item.name) === String(current))) {
      select.value = current;
    }
  }

  async function loadProperties() {
    const params=new URLSearchParams();
    const q=document.getElementById('propertySearch').value.trim();
    const status=document.getElementById('statusFilter').value;
    const purpose=document.getElementById('purposeFilter').value;
    const uploader=document.getElementById('uploaderFilter')?.value || '';
    const uploadedFrom=document.getElementById('uploadedFrom')?.value || '';
    const uploadedTo=document.getElementById('uploadedTo')?.value || '';
    const clearDatesButton=document.getElementById('clearUploadDates');
    if(clearDatesButton) clearDatesButton.disabled=!uploadedFrom && !uploadedTo;
    if(uploadedFrom && uploadedTo && uploadedFrom > uploadedTo){
      showMessage('The start date must be on or before the end date.','error');
      return;
    }
    if(q) params.set('q',q); if(status) params.set('status',status); if(purpose) params.set('purpose',purpose); if(uploader) params.set('uploader', uploader);
    if(uploadedFrom) params.set('created_from',uploadedFrom); if(uploadedTo) params.set('created_to',uploadedTo);
    body.innerHTML='<tr><td colspan="10" class="empty-row">Loading properties…</td></tr>';
    const response=await fetch(`${api}?${params.toString()}`);
    if(response.status===401){ location.href=`/t/${slug}/login`; return; }
    if(!response.ok){ body.innerHTML='<tr><td colspan="10" class="empty-row error">Unable to load properties.</td></tr>'; return; }
    const data=await response.json(); setStats(data.stats); populateUploaderFilter(data.uploaders || []);
    if(!data.items.length){ body.innerHTML='<tr><td colspan="10" class="empty-row">No properties found. Add your first listing.</td></tr>'; return; }
    body.innerHTML=data.items.map(row=>`
      <tr>
        <td><div class="listing-meta">${niceText(row.area)}</div></td>
        <td><div class="listing-meta">${niceText([row.community,row.building].filter(Boolean).join(' · '))}</div></td>
        <td><span class="purpose-badge ${String(row.purpose || '').toLowerCase()}">${displayPurpose(row.purpose)}</span></td>
        <td><strong class="table-strong">${niceText(row.property_type)}</strong><small>${row.bedrooms ?? '—'} Bedrooms · ${row.bathrooms ?? '—'} Bathrooms</small></td>
        <td><strong class="table-strong">${money(row)}</strong></td>
        
        <td><span class="${statusClass(row.status)}">${esc(row.status)}</span></td>
        <td><div class="listing-meta">${niceText(row.uploaded_by_name)}</div></td>
        <td><div class="listing-meta">${niceText(row.updated_by_name || '—')}</div></td>
   
        <td class="property-uploaded-at">${formatUploadedAt(row.created_at)}</td>
             <td class="actions-cell">
          <button type="button" class="row-action icon-row-action view-property-media" data-id="${esc(row.id)}" title="View property media" aria-label="View media for ${esc(row.title)}"><svg aria-hidden="true" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg></button>
          <button type="button" class="row-action icon-row-action edit-property" data-id="${esc(row.id)}" title="Edit property" aria-label="Edit ${esc(row.title)}"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L9 17l-4 1 1-4Z"/></svg></button>
          <button type="button" class="row-action icon-row-action danger archive-property" data-id="${esc(row.id)}" title="Archive property" aria-label="Archive ${esc(row.title)}"><svg aria-hidden="true" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v12h14V8M10 12h4"/></svg></button>
        </td>
      </tr>`).join('');
  }

  function resetForm(){
    form.reset();
    document.getElementById('propertyId').value='';
    document.getElementById('currency').value='AED';
    document.getElementById('size_unit').value='sqft';
    document.getElementById('status').value='ACTIVE';
    document.getElementById('purpose').value='SALE';
    document.getElementById('propertyCategory').value='RESIDENTIAL';
    populatePropertySubtypes();
    document.getElementById('uploadedByField').hidden=true;
    document.getElementById('uploaded_by_display').value='';
    document.getElementById('agentPhoneField').hidden=false;
    document.getElementById('updatedByField').hidden=true;
    document.getElementById('updated_by_display').value='';
    formError.hidden=true;
  }
  function openModal(row=null){
    resetForm();
    document.getElementById('propertyModalTitle').textContent=row?'Edit property':'Add property';
    if(row){
      document.getElementById('propertyId').value=row.id;
      document.getElementById('propertyCategory').value=categoryForPropertySubtype(row.property_type);
      populatePropertySubtypes(row.property_type);
      fields.forEach(f=>{ const el=document.getElementById(f); if(el) el.value=row[f] ?? ''; });
      document.getElementById('uploadedByField').hidden=false;
      document.getElementById('uploaded_by_display').value=row.uploaded_by_name || 'System / Import';
      document.getElementById('agentPhoneField').hidden=true;
      const updatedBy = String(row.updated_by_name || '').trim();
      document.getElementById('updatedByField').hidden=!updatedBy || updatedBy === '-';
      document.getElementById('updated_by_display').value=updatedBy;
    }
    modal.hidden=false;
    document.body.classList.add('modal-open');
  }
  function closeModal(){ modal.hidden=true; document.body.classList.remove('modal-open'); }


  const viewModal =
    document.getElementById('propertyViewModal');

  let currentViewedMedia = [];
  let currentMediaFilter = 'ALL';

  function mediaTypeLabel(value) {
    const type =
      String(value || '').toUpperCase();

    const labels = {
      IMAGE: 'Image',
      VIDEO: 'Video',
      FLOORPLAN: 'Floorplan',
      BROCHURE: 'Brochure',
      PDF: 'Document'
    };

    return labels[type] || type || 'File';
  }

  function mediaIcon(value) {
    const type =
      String(value || '').toUpperCase();

    if (type === 'IMAGE') return '▣';
    if (type === 'VIDEO') return '▶';
    if (type === 'FLOORPLAN') return '⌗';
    if (type === 'BROCHURE') return '▤';

    return '↗';
  }

  function setMediaHero(media) {
    const hero =
      document.getElementById('propertyHeroMedia');

    if (!hero) return;

    if (!media) {
      hero.innerHTML = `
        <div class="property-media-empty-state">
          <div class="property-media-empty-icon">▣</div>
          <strong>No media attached</strong>
          <span>Images and property files will appear here.</span>
        </div>`;

      return;
    }

    const type =
      String(media.media_type || '').toUpperCase();

    if (type === 'IMAGE') {
      hero.innerHTML = `
        <img
          src="${esc(media.file_url)}"
          alt="${esc(media.caption || 'Property image')}"
          loading="lazy">`;

      return;
    }

    if (type === 'VIDEO') {
      hero.innerHTML = `
        <video controls preload="metadata">
          <source src="${esc(media.file_url)}">
        </video>`;

      return;
    }

    hero.innerHTML = `
      <a
        class="property-media-document-preview"
        href="${esc(media.file_url)}"
        target="_blank"
        rel="noopener">
        <span class="document-preview-icon">${mediaIcon(type)}</span>
        <strong>${esc(media.caption || mediaTypeLabel(type))}</strong>
        <small>${esc(mediaTypeLabel(type))}</small>
        <em>Open file</em>
      </a>`;
  }

  function updateMediaCounts(media) {
    const counts = {
      ALL: media.length,
      IMAGE: 0,
      VIDEO: 0,
      FLOORPLAN: 0,
      BROCHURE: 0,
      PDF: 0
    };

    media.forEach(item => {
      const type =
        String(item.media_type || '').toUpperCase();

      if (
        Object.prototype.hasOwnProperty.call(
          counts,
          type
        )
      ) {
        counts[type] += 1;
      }
    });

    const mapping = {
      mediaCountAll: counts.ALL,
      mediaCountImages: counts.IMAGE,
      mediaCountVideos: counts.VIDEO,
      mediaCountFloorplans: counts.FLOORPLAN,
      mediaCountBrochures: counts.BROCHURE,
      mediaCountDocuments: counts.PDF
    };

    Object.entries(mapping)
      .forEach(([id, value]) => {
        const el =
          document.getElementById(id);

        if (el) {
          el.textContent = value;
        }
      });

    const total =
      document.getElementById('viewMediaCount');

    if (total) {
      total.textContent =
        `${counts.ALL} file${counts.ALL === 1 ? '' : 's'}`;
    }
  }

  function filteredMedia() {
    if (currentMediaFilter === 'ALL') {
      return currentViewedMedia;
    }

    return currentViewedMedia.filter(
      item =>
        String(
          item.media_type || ''
        ).toUpperCase() ===
        currentMediaFilter
    );
  }

  function renderMediaLibrary() {
    const media =
      filteredMedia();

    const thumbs =
      document.getElementById('propertyMediaThumbs');

    const files =
      document.getElementById('propertyFileList');

    const openAll =
      document.getElementById('openAllPropertyMedia');

    if (!thumbs || !files) {
      return;
    }

    if (openAll) {
      openAll.hidden =
        !media.length;
    }

    if (!media.length) {
      thumbs.innerHTML = '';

      files.innerHTML = `
        <div class="property-media-empty-state small">
          No media found for this filter.
        </div>`;

      setMediaHero(null);

      return;
    }

    const visual =
      media.filter(item =>
        ['IMAGE', 'VIDEO'].includes(
          String(
            item.media_type || ''
          ).toUpperCase()
        )
      );

    setMediaHero(
      visual[0] ||
      media[0]
    );

    thumbs.innerHTML =
      visual.map(
        (item, index) => {
          const type =
            String(
              item.media_type || ''
            ).toUpperCase();

          if (type === 'IMAGE') {
            return `
              <button
                class="property-media-thumb ${
                  index === 0 ? 'active' : ''
                }"
                type="button"
                data-media-index="${
                  media.indexOf(item)
                }">
                <img
                  src="${esc(item.file_url)}"
                  alt=""
                  loading="lazy">
              </button>`;
          }

          return `
            <button
              class="property-media-thumb video ${
                index === 0 ? 'active' : ''
              }"
              type="button"
              data-media-index="${
                media.indexOf(item)
              }">
              <span>▶</span>
            </button>`;
        }
      )
      .join('');

    files.innerHTML =
      media.map(
        (item, index) => `
          <button
            class="property-media-file-card"
            type="button"
            data-file-index="${index}">
            <span class="property-media-file-icon">
              ${mediaIcon(item.media_type)}
            </span>
            <span class="property-media-file-info">
              <strong>
                ${esc(
                  item.caption ||
                  mediaTypeLabel(item.media_type)
                )}
              </strong>
              <small>
                ${esc(mediaTypeLabel(item.media_type))}
              </small>
            </span>
            <span class="property-media-file-action">
              View
            </span>
          </button>`
      )
      .join('');

    thumbs
      .querySelectorAll('[data-media-index]')
      .forEach(button => {
        button.addEventListener(
          'click',
          () => {
            thumbs
              .querySelectorAll('.property-media-thumb')
              .forEach(item =>
                item.classList.remove('active')
              );

            button.classList.add('active');

            const index =
              Number(
                button.dataset.mediaIndex
              );

            setMediaHero(
              media[index]
            );
          }
        );
      });

    files
      .querySelectorAll('[data-file-index]')
      .forEach(button => {
        button.addEventListener(
          'click',
          () => {
            const item =
              media[
                Number(
                  button.dataset.fileIndex
                )
              ];

            if (!item) return;

            const type =
              String(
                item.media_type || ''
              ).toUpperCase();

            if (
              ['IMAGE', 'VIDEO'].includes(type)
            ) {
              setMediaHero(item);

              return;
            }

            window.open(
              item.file_url,
              '_blank',
              'noopener'
            );
          }
        );
      });
  }

  function setMediaFilter(type) {
    currentMediaFilter =
      String(
        type || 'ALL'
      ).toUpperCase();

    document
      .querySelectorAll('.media-filter')
      .forEach(button => {
        button.classList.toggle(
          'active',
          button.dataset.type ===
            currentMediaFilter
        );
      });

    renderMediaLibrary();
  }

  async function viewProperty(id) {
    const response =
      await fetch(
        `${api}/${id}`
      );

    if (!response.ok) {
      showMessage(
        'Unable to load property media.',
        'error'
      );

      return;
    }

    const row =
      await response.json();

    currentViewedMedia =
      row.media || [];

    const detailValues = [
      ['Reference', row.reference_number],
      ['Purpose', String(row.purpose || '').toUpperCase() === 'SALE' ? 'For sale' : String(row.purpose || '').toUpperCase() === 'RENT' ? 'For rent' : row.purpose],
      ['Property type', row.property_type],
      ['Status', row.status],
      ['Area', row.area],
      ['Community', row.community],
      ['Building', row.building],
      ['Bedrooms', row.bedrooms],
      ['Bathrooms', row.bathrooms],
      ['Price', row.price == null ? null : `${row.currency || 'AED'} ${Number(row.price).toLocaleString()}`],
      ['Size', row.size == null ? null : `${formatDecimal(row.size)} ${row.size_unit === 'sqm' ? 'sq m' : 'sq ft'}`],
      ['Furnishing', row.furnishing],
      ['Agent name', row.agent_name],
      ['Agent phone', row.agent_phone],
      ['Uploaded by', row.uploaded_by_name],
      ['Last edited by', row.updated_by_name],
      ['Source', row.source],
      ['Created', row.created_at ? new Date(row.created_at).toLocaleString() : null],
      ['Last updated', row.updated_at ? new Date(row.updated_at).toLocaleString() : null],
      ['Latitude', row.latitude],
      ['Longitude', row.longitude],
      ['Description', row.description]
    ];
    document.getElementById('propertyDetailsList').innerHTML = detailValues
      .map(([label, value]) => `<div class="property-detail-item${label === 'Description' ? ' description' : ''}"><span>${esc(label)}</span><strong>${niceText(value)}</strong></div>`)
      .join('');

    currentMediaFilter =
      'ALL';

    const title =
      document.getElementById('viewPropertyTitle');

    const reference =
      document.getElementById('viewPropertyReference');

    const footerReference =
      document.getElementById('viewFooterReference');

    if (title) {
      title.textContent =
        row.title ||
        'Property media';
    }

    if (reference) {
      reference.textContent =
        row.reference_number ||
        '—';
    }

    if (footerReference) {
      footerReference.textContent =
        row.reference_number ||
        '—';
    }

    updateMediaCounts(
      currentViewedMedia
    );

    setMediaFilter(
      'ALL'
    );

    if (viewModal) {
      viewModal.hidden =
        false;
    }

    document
      .body
      .classList
      .add(
        'modal-open'
      );
  }

  function closeViewModal() {
    if (viewModal) {
      viewModal.hidden =
        true;
    }

    document
      .body
      .classList
      .remove(
        'modal-open'
      );
  }


  async function editProperty(id){ const response=await fetch(`${api}/${id}`); if(!response.ok){showMessage('Unable to open property.','error');return;} openModal(await response.json()); }
  async function archiveProperty(id){ if(!confirm('Archive this property? It will no longer appear in active inventory.')) return; const response=await fetch(`${api}/${id}`,{method:'DELETE'}); if(!response.ok){ const d=await response.json().catch(()=>({})); showMessage(d.detail||'Unable to archive property.','error'); return;} showMessage('Property archived.','success'); loadProperties(); }

  form.addEventListener('submit', async e=>{
    e.preventDefault(); formError.hidden=true;
    const id=document.getElementById('propertyId').value;
    const payload={}; fields.forEach(f=>{ const el=document.getElementById(f); payload[f]=el ? el.value : null; });
    const response=await fetch(id?`${api}/${id}`:api,{method:id?'PUT':'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const data=await response.json().catch(()=>({}));
    if(!response.ok){ formError.textContent=data.detail||'Unable to save property.'; formError.hidden=false; return; }
    closeModal(); showMessage(id?'Property updated.':'Property created.','success'); loadProperties();
  });

  body.addEventListener('click', e=>{
    const viewMedia=e.target.closest('.view-property-media');
    const edit=e.target.closest('.edit-property');
    const archive=e.target.closest('.archive-property');

    if(viewMedia) viewProperty(viewMedia.dataset.id);
    if(edit) editProperty(edit.dataset.id);
    if(archive) archiveProperty(archive.dataset.id);
  });
  document.getElementById('bulkImportButton')?.addEventListener('click',()=>{location.href=`/t/${slug}/properties/import`;});
  document.getElementById('addPropertyButton').addEventListener('click',()=>openModal());
  document.getElementById('closePropertyModal').addEventListener('click',closeModal);
  document.getElementById('cancelProperty').addEventListener('click',closeModal);
  document.getElementById('refreshProperties').addEventListener('click',loadProperties);
  document.getElementById('statusFilter').addEventListener('change',loadProperties);
  document.getElementById('purposeFilter').addEventListener('change',loadProperties);
  document.getElementById('propertyCategory').addEventListener('change',()=>populatePropertySubtypes());
  const uploaderFilter = document.getElementById('uploaderFilter'); if (uploaderFilter) uploaderFilter.addEventListener('change', loadProperties);
  document.getElementById('uploadedFrom')?.addEventListener('change',loadProperties);
  document.getElementById('uploadedTo')?.addEventListener('change',loadProperties);
  document.getElementById('clearUploadDates')?.addEventListener('click',()=>{
    document.getElementById('uploadedFrom').value='';
    document.getElementById('uploadedTo').value='';
    loadProperties();
  });
  document.getElementById('propertySearch').addEventListener('input',()=>{clearTimeout(searchTimer);searchTimer=setTimeout(loadProperties,300);});
  modal.addEventListener('click',e=>{if(e.target===modal) closeModal();});
  document
    .getElementById('closePropertyViewModal')
    ?.addEventListener(
      'click',
      closeViewModal
    );

  document
    .getElementById('closePropertyViewFooter')
    ?.addEventListener(
      'click',
      closeViewModal
    );

  document
    .getElementById('openAllPropertyMedia')
    ?.addEventListener(
      'click',
      () => {
        filteredMedia()
          .forEach(item => {
            window.open(
              item.file_url,
              '_blank',
              'noopener'
            );
          });
      }
    );

  document
    .getElementById('propertyMediaFilters')
    ?.addEventListener(
      'click',
      event => {
        const button =
          event.target.closest(
            '.media-filter'
          );

        if (!button) {
          return;
        }

        setMediaFilter(
          button.dataset.type
        );
      }
    );

  viewModal
    ?.addEventListener(
      'click',
      event => {
        if (
          event.target ===
          viewModal
        ) {
          closeViewModal();
        }
      }
    );

  document.getElementById('logoutButton')?.addEventListener('click',async()=>{await fetch(`/t/${encodeURIComponent(slug)}/api/auth/logout`,{method:'POST'}).catch(()=>{});location.href=`/t/${slug}/login`;});
  loadProperties();
})();
