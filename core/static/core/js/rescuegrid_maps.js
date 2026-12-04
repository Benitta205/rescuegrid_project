/**
 * RescueGrid Interactive High-Performance Mapping Engine
 * Optimized for Kerala Disaster Coordination & Rapid Field Dispatch
 */
(function(window) {
  'use strict';

  const KERALA_CENTER = [10.5276, 76.2144]; // Thrissur / Central Kerala
  const DEFAULT_ZOOM = 8;

  // Curated Kerala Hotspots & Disaster Nodes for instant (0ms) reverse/forward lookup
  const KERALA_PRESETS = [
    { name: "Aluva (Periyar Basin), Ernakulam", lat: 10.1076, lng: 76.3516 },
    { name: "Meppadi (Landslide Zone), Wayanad", lat: 11.5512, lng: 76.1264 },
    { name: "Kalpetta, Wayanad", lat: 11.6103, lng: 76.0827 },
    { name: "Munnar (High Ranges), Idukki", lat: 10.0889, lng: 77.0595 },
    { name: "Kuttanad (Waterlogged Delta), Alappuzha", lat: 9.4265, lng: 76.4716 },
    { name: "Chalakudy, Thrissur", lat: 10.3070, lng: 76.3330 },
    { name: "Chengannur, Alappuzha", lat: 9.3175, lng: 76.6120 },
    { name: "Nilambur, Malappuram", lat: 11.2770, lng: 76.2260 },
    { name: "Kochi / Ernakulam City", lat: 9.9816, lng: 76.2999 },
    { name: "Thiruvananthapuram (Capital)", lat: 8.5241, lng: 76.9366 },
    { name: "Kozhikode (Calicut)", lat: 11.2588, lng: 75.7804 },
    { name: "Thrissur Cultural Capital", lat: 10.5276, lng: 76.2144 },
    { name: "Palakkad Gap", lat: 10.7867, lng: 76.6548 },
    { name: "Kannur", lat: 11.8745, lng: 75.3704 },
    { name: "Kollam (Quilon)", lat: 8.8932, lng: 76.6141 },
    { name: "Kottayam", lat: 9.5916, lng: 76.5222 },
    { name: "Pathanamthitta", lat: 9.2648, lng: 76.7870 },
    { name: "Kasaragod", lat: 12.5102, lng: 74.9852 },
    { name: "Idukki Painavu", lat: 9.8494, lng: 76.9806 },
    { name: "Varkala Coastal", lat: 8.7379, lng: 76.7163 },
    { name: "Wayanad Mananthavady", lat: 11.8028, lng: 76.0035 }
  ];

  // In-memory geocoding cache: "lat_round,lng_round" -> place_name
  const geocodeCache = new Map();

  // Populate presets into cache
  KERALA_PRESETS.forEach(p => {
    const key = `${p.lat.toFixed(2)},${p.lng.toFixed(2)}`;
    geocodeCache.set(key, p.name);
  });

  function createBaseLayers() {
    // 1. Humanitarian OpenStreetMap (Original proven working layer in RescueGrid, NO API KEY, NO 403 BLOCK)
    const osmHumanitarian = L.tileLayer('https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png', {
      maxZoom: 19,
      subdomains: 'abc',
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a> contributors, Tiles by <a href="https://www.hotosm.org/" target="_blank">HOT</a>',
      updateWhenIdle: true,
      keepBuffer: 3
    });

    // 2. Esri World Street Map: Clean, high-legibility English place names, roads & infrastructure (NO API KEY, NO BLOCK)
    const esriStreets = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19,
      attribution: 'Tiles &copy; Esri &mdash; Source: Esri, DeLorme, NAVTEQ, TomTom',
      updateWhenIdle: true,
      keepBuffer: 3
    });

    // 3. Esri Topographic (Elevation & river basins)
    const esriTopo = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19,
      attribution: 'Tiles &copy; Esri',
      updateWhenIdle: true,
      keepBuffer: 3
    });

    // 4. Esri Satellite Imagery (Aerial terrain)
    const esriSatellite = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 18,
      attribution: 'Tiles &copy; Esri',
      updateWhenIdle: true,
      keepBuffer: 3
    });

    return {
      'Disaster Relief (OSM HOT)': osmHumanitarian,
      'Detailed Street Map (Esri)': esriStreets,
      'Topography & Rivers (Esri)': esriTopo,
      'Satellite Imagery (Esri)': esriSatellite
    };
  }

  /**
   * Initializes a high-performance Leaflet map
   */
  function initMap(containerId, options = {}) {
    const center = options.center || KERALA_CENTER;
    const zoom = options.zoom || DEFAULT_ZOOM;

    const map = L.map(containerId, {
      center: center,
      zoom: zoom,
      preferCanvas: true, // Hardware-accelerated canvas rendering
      zoomControl: true,
      scrollWheelZoom: true,
      ...options
    });

    const baseLayers = createBaseLayers();
    // Default to OSM Humanitarian (original proven working layer)
    baseLayers['Disaster Relief (OSM HOT)'].addTo(map);

    // Auto-fallback: If any network/CORS issue occurs, seamlessly fallback to Esri Streets
    baseLayers['Disaster Relief (OSM HOT)'].on('tileerror', function() {
      if (!map.hasLayer(baseLayers['Detailed Street Map (Esri)'])) {
        try {
          map.removeLayer(baseLayers['Disaster Relief (OSM HOT)']);
          baseLayers['Detailed Street Map (Esri)'].addTo(map);
        } catch(e) {}
      }
    });

    L.control.layers(baseLayers, null, { position: 'topright', collapsed: true }).addTo(map);

    // Add scale bar
    L.control.scale({ imperial: false, metric: true, position: 'bottomleft' }).addTo(map);

    // Auto-invalidate size after layout renders
    setTimeout(() => {
      try { map.invalidateSize(); } catch(e) {}
    }, 250);

    return map;
  }

  /**
   * Fast SVG Pin Icon Builder
   */
  function createPinIcon(type = 'disaster', options = {}) {
    let color = '#DC2626'; // Alert Red
    let pulseHtml = '';
    let iconSymbol = '📍';

    if (type === 'disaster') {
      color = options.severity === 'high' ? '#B91C1C' : (options.severity === 'medium' ? '#EA580C' : '#2563EB');
      iconSymbol = '⚠️';
      pulseHtml = `<div class="rg-pulse-ring" style="border-color:${color};"></div>`;
    } else if (type === 'resolved') {
      color = '#10B981'; // Green
      iconSymbol = '✔';
    } else if (type === 'volunteer_accepted' || type === 'volunteer_assigned') {
      color = '#059669'; // Green
      iconSymbol = '👷';
    } else if (type === 'volunteer_available' || type === 'candidate') {
      color = '#0284C7'; // Blue
      iconSymbol = '👤';
    } else if (type === 'volunteer_pending') {
      color = '#D97706'; // Amber
      iconSymbol = '⏳';
    } else if (type === 'home') {
      color = '#7C3AED'; // Purple
      iconSymbol = '🏠';
    }

    const html = `
      <div class="rg-map-pin-wrap" style="position:relative;display:flex;align-items:center;justify-content:center;">
        ${pulseHtml}
        <div style="background:${color};color:#fff;width:34px;height:34px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);display:flex;align-items:center;justify-content:center;box-shadow:0 3px 8px rgba(0,0,0,0.35);border:2px solid #ffffff;">
          <span style="transform:rotate(45deg);font-size:14px;line-height:1;">${iconSymbol}</span>
        </div>
      </div>
    `;

    return L.divIcon({
      html: html,
      className: 'rg-custom-pin',
      iconSize: [34, 34],
      iconAnchor: [17, 34],
      popupAnchor: [0, -32]
    });
  }

  /**
   * Reverse Geocodes coordinates to a clean place name.
   * Debounced with local caching.
   */
  let reverseDebounceTimer = null;
  function reverseGeocode(lat, lng, callback) {
    if (lat == null || lng == null) return;
    const nLat = parseFloat(lat);
    const nLng = parseFloat(lng);
    const key = `${nLat.toFixed(2)},${nLng.toFixed(2)}`;

    // 1. Check in-memory cache
    if (geocodeCache.has(key)) {
      callback(geocodeCache.get(key));
      return;
    }

    // 2. Check if near any Kerala preset (< 5km)
    for (const p of KERALA_PRESETS) {
      const dLat = Math.abs(p.lat - nLat);
      const dLng = Math.abs(p.lng - nLng);
      if (dLat < 0.04 && dLng < 0.04) {
        geocodeCache.set(key, p.name);
        callback(p.name);
        return;
      }
    }

    // 3. Fallback to OpenStreetMap Nominatim with debouncing
    clearTimeout(reverseDebounceTimer);
    reverseDebounceTimer = setTimeout(() => {
      fetch(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${nLat}&lon=${nLng}&zoom=14&addressdetails=1`, {
        headers: { 'Accept': 'application/json' }
      })
      .then(res => res.json())
      .then(data => {
        let name = "Kerala Region";
        if (data && data.address) {
          const addr = data.address;
          const town = addr.suburb || addr.town || addr.village || addr.city_district || addr.city || addr.county || addr.state_district;
          const district = addr.state_district || addr.county || "";
          name = town ? `${town}${district && district !== town ? ', ' + district : ''}, Kerala` : (data.display_name.split(',').slice(0, 3).join(','));
        }
        geocodeCache.set(key, name);
        callback(name);
      })
      .catch(() => {
        // Fallback on network error
        const fallback = `Location (${nLat.toFixed(4)}, ${nLng.toFixed(4)}), Kerala`;
        callback(fallback);
      });
    }, 400);
  }

  /**
   * Forward Geocodes a place name query to [lat, lng, displayName]
   */
  function forwardGeocode(query, callback) {
    if (!query || !query.trim()) return;
    const q = query.trim().toLowerCase();

    // 1. Search in local presets
    const matched = KERALA_PRESETS.find(p => p.name.toLowerCase().includes(q));
    if (matched) {
      callback({ lat: matched.lat, lng: matched.lng, name: matched.name });
      return;
    }

    // 2. Search OpenStreetMap Nominatim
    const searchUrl = `https://nominatim.openstreetmap.org/search?format=json&q=${encodeURIComponent(query + ', Kerala, India')}&limit=1`;
    fetch(searchUrl, {
      headers: { 'Accept': 'application/json' }
    })
    .then(res => res.json())
    .then(data => {
      if (data && data.length > 0) {
        callback({
          lat: parseFloat(data[0].lat),
          lng: parseFloat(data[0].lon),
          name: data[0].display_name.split(',').slice(0, 3).join(',')
        });
      } else {
        callback(null);
      }
    })
    .catch(() => callback(null));
  }

  /**
   * Helper to attach CSS styles for pulse rings and map markers once
   */
  function injectMapStyles() {
    if (document.getElementById('rg-map-injected-styles')) return;
    const style = document.createElement('style');
    style.id = 'rg-map-injected-styles';
    style.innerHTML = `
      .rg-pulse-ring {
        position: absolute;
        width: 44px;
        height: 44px;
        border-radius: 50%;
        border: 3px solid #DC2626;
        animation: rg-pulse 2s infinite ease-out;
        pointer-events: none;
        top: -5px;
        left: -5px;
      }
      @keyframes rg-pulse {
        0% { transform: scale(0.6); opacity: 1; }
        100% { transform: scale(2.0); opacity: 0; }
      }
      .rg-custom-pin {
        background: transparent !important;
        border: none !important;
      }
      .leaflet-popup-content-wrapper {
        border-radius: 10px !important;
        box-shadow: 0 8px 24px rgba(0,0,0,0.18) !important;
        padding: 4px !important;
        font-family: inherit !important;
      }
      .leaflet-popup-content {
        margin: 10px 14px !important;
        font-size: 13px !important;
        line-height: 1.4 !important;
      }
      .rg-map-ctrl-bar {
        background: rgba(255,255,255,0.96);
        backdrop-filter: blur(8px);
        padding: 10px 14px;
        border-radius: 8px;
        border: 1px solid var(--border, #E5E7EB);
        box-shadow: 0 4px 12px rgba(0,0,0,0.06);
        display: flex;
        align-items: center;
        gap: 10px;
        flex-wrap: wrap;
        margin-bottom: 12px;
      }
      .rg-quick-chip {
        font-size: 11px;
        padding: 4px 9px;
        border-radius: 20px;
        background: #F3F4F6;
        color: #374151;
        cursor: pointer;
        border: 1px solid #E5E7EB;
        transition: all 0.15s ease;
        white-space: nowrap;
      }
      .rg-quick-chip:hover {
        background: #E5E7EB;
        color: #111827;
        transform: translateY(-1px);
      }
    `;
    document.head.appendChild(style);
  }

  // Inject styles on script load
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', injectMapStyles);
  } else {
    injectMapStyles();
  }

  // Export to window
  window.RescueGridMap = {
    KERALA_CENTER,
    DEFAULT_ZOOM,
    KERALA_PRESETS,
    initMap,
    createPinIcon,
    reverseGeocode,
    forwardGeocode
  };

})(window);
