"use client";
import { useEffect, useRef, useState } from "react";
import type * as maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { FeatureCollection, Point } from "geojson";
import {
  Place,
  categoryVisual,
  categoryVisuals,
  categoryMarkerSvg,
} from "@/entities/place";
import { Crosshair, Layers } from "lucide-react";
import { locationControl } from "./location-control";
const style = process.env.NEXT_PUBLIC_MAP_STYLE_URL;
type Props = {
  data?: FeatureCollection<Point> & { total: number };
  clustered?: boolean;
  markerMode?: "category" | "renovation";
  clusterDataLocally?: boolean;
  rasterFallback?: boolean;
  onClusterChange?: (enabled: boolean) => void;
  places: Place[];
  selected: number | null;
  onSelect: (id: number) => void;
  onSourceSelect?: (point: {
    id: number;
    name: string;
    status: "Расселён" | "Идёт процесс расселения" | "Запланирован" | null;
    color: string;
  }) => void;
  onBounds?: (bbox: string, zoom: number) => void;
  onPoint?: (lon: number, lat: number) => void;
  pointHint?: string;
  showLabel?: boolean;
  labelText?: string;
  editable?: boolean;
  markerDisabled?: boolean;
  center?: [number, number];
  focusBounds?: [number, number, number, number];
};
export function MapPanel({
  data,
  clustered = true,
  markerMode = "category",
  clusterDataLocally = false,
  rasterFallback = false,
  onClusterChange,
  places,
  selected,
  onSelect,
  onSourceSelect,
  onBounds,
  onPoint,
  pointHint,
  showLabel = true,
  labelText,
  editable = false,
  markerDisabled = false,
  center,
  focusBounds,
}: Props) {
  const [initial] = useState(() => ({
    center, serverClusters: !!data && !clusterDataLocally, markerMode, clustered,
    style: (rasterFallback ? {
      version: 8 as const,
      sources: { carto: { type: "raster" as const, tiles: [
        "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
        "https://b.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
        "https://c.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
        "https://d.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
      ], tileSize: 256, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>', maxzoom: 19 } },
      layers: [{ id: "carto", type: "raster" as const, source: "carto" }],
    } : style || undefined),
  }));
  const [locationError, setLocationError] = useState("");
  const root = useRef<HTMLDivElement>(null),
    map = useRef<maplibregl.Map | null>(null),
    [error, setError] = useState(
      initial.style
        ? ""
        : "Картографическая подложка не настроена. Список и поиск доступны.",
    ),
    [ready, setReady] = useState(false);
  const editMarker = useRef<maplibregl.Marker | null>(null);
  const dragging = useRef(false);
  const currentPlaces = useRef(places);
  useEffect(() => {
    currentPlaces.current = places;
  }, [places]);
  const callbacks = useRef({ onSelect, onBounds, onPoint, onSourceSelect });
  useEffect(() => {
    callbacks.current = { onSelect, onBounds, onPoint, onSourceSelect };
  }, [onSelect, onBounds, onPoint, onSourceSelect]);
  useEffect(() => {
    if (!root.current) return;
    if (!initial.style) return;
    let m: maplibregl.Map;
    let disposed = false;
    async function initialize() {
      try {
        const maplibregl = await import("maplibre-gl");
        if (disposed || !root.current || !initial.style) return;
        const markerKeys = (initial.markerMode === "renovation" ? [] : Object.keys(categoryVisuals)) as Array<
          keyof typeof categoryVisuals
        >;
        const markers = (
          await Promise.all(
            markerKeys.map(async (key) => {
              try {
                const image = new Image();
                image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(categoryMarkerSvg(key))}`;
                await image.decode();
                const canvas = document.createElement("canvas");
                canvas.width = canvas.height = 72;
                const context = canvas.getContext("2d");
                if (!context) return null;
                context.drawImage(image, 0, 0);
                return { key, pixels: context.getImageData(0, 0, 72, 72) };
              } catch (cause) {
                console.error(`Category marker "${key}" failed`, cause);
                return null;
              }
            }),
          )
        ).filter((marker): marker is NonNullable<typeof marker> => marker !== null);
        if (initial.markerMode !== "renovation" && !markers.some((marker) => marker.key === "other")) {
          throw new Error("Marker rendering unavailable");
        }
        if (disposed) return;
        maplibregl.setWorkerUrl("/vendor/maplibre/maplibre-gl-worker.mjs");
        m = new maplibregl.Map({
          container: root.current,
          style: initial.style,
          center: initial.center || [37.62, 55.75],
          zoom: initial.center ? 12 : 9,
          attributionControl: { compact: false },
          locale: {
            "GeolocateControl.FindMyLocation": "Моё местоположение",
            "GeolocateControl.LocationNotAvailable": "Местоположение недоступно",
          },
        });
        map.current = m;
        const observer = new ResizeObserver(() => m.resize());
        observer.observe(root.current);
        m.on("remove", () => observer.disconnect());
        m.addControl(new maplibregl.NavigationControl(), "bottom-right");
        m.addControl(locationControl(maplibregl, setLocationError), "bottom-right");
        m.on("error", () =>
          setError(
            "Не удалось загрузить карту. Проверьте соединение или повторите позже.",
          ),
        );
        m.on("load", () => {
          // Prefer Russian names, then the local spelling supplied by the tiles.
          for (const layer of m.getStyle().layers) {
            if (layer.type !== "symbol" || !layer.layout?.["text-field"])
              continue;
            const field = layer.layout["text-field"];
            if (!/name/.test(JSON.stringify(field))) continue;
            m.setLayoutProperty(layer.id, "text-field", [
              "coalesce",
              ["get", "name:ru"],
              ["get", "name_ru"],
              ["get", "name"],
              "",
            ]);
          }
          setReady(true);
          setError("");
          for (const marker of markers) {
            m.addImage(`category-${marker.key}`, marker.pixels, {
              pixelRatio: 2,
            });
          }
          m.addSource("places", {
            type: "geojson",
            data: { type: "FeatureCollection", features: [] },
            cluster: !initial.serverClusters && initial.clustered,
            clusterRadius: 45,
            clusterMaxZoom: 14,
          });
          m.addLayer({
            id: "clusters",
            type: "circle",
            source: "places",
            filter: ["has", "point_count"],
            paint: {
              "circle-color": "#87bfe0",
              "circle-radius": [
                "step",
                ["get", "point_count"],
                22,
                20,
                28,
                80,
                34,
              ],
              "circle-stroke-width": 4,
              "circle-stroke-color": "#274052",
            },
          });
          m.addLayer({
            id: "cluster-count",
            type: "symbol",
            source: "places",
            filter: ["has", "point_count"],
            layout: {
              "text-field": ["get", "point_count_abbreviated"],
              "text-size": 14,
              ...(typeof initial.style !== "string" ? { "text-font": ["Noto Sans Regular"] } : {}),
            },
            paint: { "text-color": "#101820" },
          });
          m.addLayer({
            id: "point-selection",
            type: "circle",
            source: "places",
            filter: ["!", ["has", "point_count"]],
            paint: {
              "circle-radius": 0,
              "circle-opacity": 0,
              "circle-stroke-width": 0,
              "circle-stroke-color": "#ffffff",
            },
          });
          if (initial.markerMode === "renovation") m.addLayer({
            id: "points", type: "circle", source: "places",
            filter: ["!", ["has", "point_count"]],
            paint: {
              "circle-radius": 8,
              "circle-color": [
                "coalesce",
                ["get", "source_color"],
                ["match", ["get", "status"], "planned", "#60a5fa", "in_progress", "#facc15", "completed", "#4ade80", "#94a3b8"],
              ],
              "circle-stroke-color": "#101419", "circle-stroke-width": 2,
            },
          });
          else m.addLayer({
            id: "points",
            type: "symbol",
            source: "places",
            filter: ["!", ["has", "point_count"]],
            layout: {
              "icon-image": [
                "coalesce",
                ["get", "category_icon"],
                "category-other",
              ],
              "icon-size": 1,
              "icon-allow-overlap": true,
              "icon-ignore-placement": true,
            },
          });
          const sourcePopup = new maplibregl.Popup({
            closeButton: false,
            closeOnClick: false,
            offset: 12,
          });
          let sourceCardPinned = false;
          const showSourceCard = (
            event: maplibregl.MapLayerMouseEvent,
            pinned = false,
          ) => {
            const properties = event.features?.[0]?.properties;
            if (
              typeof properties?.name !== "string" ||
              typeof properties.source_color !== "string" ||
              !Number.isSafeInteger(properties.source_id)
            )
              return;
            const card = document.createElement("div");
            card.className = "map-source-popup";
            const heading = document.createElement("div");
            heading.className = "map-source-popup-heading";
            const name = document.createElement("strong");
            name.textContent = properties.name;
            heading.append(name);
            if (pinned) {
              const close = document.createElement("button");
              close.type = "button";
              close.className = "map-source-popup-close";
              close.setAttribute("aria-label", "Закрыть карточку");
              close.textContent = "×";
              close.addEventListener("click", (clickEvent) => {
                clickEvent.stopPropagation();
                sourceCardPinned = false;
                sourcePopup.remove();
              });
              heading.append(close);
            }
            card.append(heading);
            if (pinned) {
              const id = document.createElement("small");
              id.textContent = `ID MosMap: ${properties.source_id}`;
              const status = document.createElement("small");
              status.textContent =
                typeof properties.source_status === "string"
                  ? `Предполагаемый статус: ${properties.source_status}`
                  : "Статус не определён по данным источника";
              card.append(id, status);
            } else {
              const source = document.createElement("small");
              source.textContent = "Точка карты MosMap";
              card.append(source);
            }
            sourcePopup.setLngLat(event.lngLat).setDOMContent(card).addTo(m);
          };
          for (const layer of ["points", "clusters"]) {
            m.on("mouseenter", layer, () => {
              m.getCanvas().style.cursor = "pointer";
            });
            m.on("mouseleave", layer, () => {
              m.getCanvas().style.cursor = "";
            });
          }
          m.on("mousemove", "points", (event) => {
            if (!sourceCardPinned) showSourceCard(event);
          });
          m.on("mouseleave", "points", () => {
            if (!sourceCardPinned) sourcePopup.remove();
          });
          m.on("click", "points", (e) => {
            const id = e.features?.[0]?.properties?.id;
            if (id) callbacks.current.onSelect(Number(id));
            else {
              const properties = e.features?.[0]?.properties;
              if (
                typeof properties?.source_id !== "number" ||
                typeof properties.name !== "string"
              )
                return;
              sourcePopup.remove();
              sourceCardPinned = false;
              callbacks.current.onSourceSelect?.({
                id: properties.source_id,
                name: properties.name,
                status:
                  typeof properties.source_status === "string"
                    ? properties.source_status as
                        | "Расселён"
                        | "Идёт процесс расселения"
                        | "Запланирован"
                    : null,
                color:
                  typeof properties.source_color === "string"
                    ? properties.source_color
                    : "#A855F7",
              });
            }
          });
          m.on("click", "clusters", async (e) => {
            const f = e.features?.[0];
            if (!f || f.geometry.type !== "Point") return;
            if (initial.serverClusters) {
              m.fitBounds(
                [
                  [f.properties.west, f.properties.south],
                  [f.properties.east, f.properties.north],
                ],
                { padding: 70, maxZoom: 22 },
              );
              return;
            }
            const zoom = await (
              m.getSource("places") as GeoJSONSource
            ).getClusterExpansionZoom(f.properties.cluster_id);
            m.easeTo({
              center: f.geometry.coordinates as [number, number],
              zoom,
            });
          });
          const publish = () => {
            const b = m.getBounds();
            const wrap = (lon: number) =>
              ((((lon + 180) % 360) + 360) % 360) - 180;
            const world = b.getEast() - b.getWest() >= 360;
            callbacks.current.onBounds?.(
              [
                world ? -180 : wrap(b.getWest()),
                Math.max(-90, b.getSouth()),
                world ? 180 : wrap(b.getEast()),
                Math.min(90, b.getNorth()),
              ].join(","),
              Math.floor(m.getZoom()),
            );
          };
          publish();
          m.on("moveend", publish);
        });
      } catch (cause) {
        console.error("Map initialization failed", cause);
        setError(
          "Не удалось запустить карту. Попробуйте обновить страницу или используйте список.",
        );
      }
    }
    void initialize();
    return () => {
      disposed = true;
      m?.remove();
      map.current = null;
    };
  }, [initial]);
  useEffect(() => {
    if (!ready || !map.current || !editable) return;
    const m = map.current;
    let cancelled = false;
    let marker: maplibregl.Marker | undefined;
    for (const layer of ["points", "point-selection"])
      m.setLayoutProperty(layer, "visibility", "none");
    void import("maplibre-gl").then((lib) => {
      if (cancelled || !currentPlaces.current[0]) return;
      const p = currentPlaces.current[0];
      marker = new lib.Marker({ draggable: true, color: "#8ac4e4" })
        .setLngLat([p.longitude, p.latitude])
        .addTo(m);
      editMarker.current = marker;
      marker.getElement().setAttribute("aria-label", "Переместить точку места");
      marker.getElement().style.cursor = "grab";
      const publish = () => {
        const point = marker!.getLngLat().wrap();
        callbacks.current.onPoint?.(
          point.lng,
          Math.max(-85, Math.min(85, point.lat)),
        );
      };
      marker.on("dragstart", () => {
        dragging.current = true;
      });
      marker.on("drag", publish);
      marker.on("dragend", () => {
        dragging.current = false;
        publish();
      });
    });
    return () => {
      cancelled = true;
      marker?.remove();
      editMarker.current = null;
      dragging.current = false;
      if (map.current === m)
        for (const layer of ["points", "point-selection"])
          if (m.getLayer(layer))
            m.setLayoutProperty(layer, "visibility", "visible");
    };
  }, [ready, editable]);
  useEffect(() => {
    if (!dragging.current && places[0])
      editMarker.current?.setLngLat([places[0].longitude, places[0].latitude]);
    editMarker.current?.setDraggable(!markerDisabled);
  }, [places, markerDisabled]);
  useEffect(() => {
    if (!ready || !map.current?.getSource("places")) return;
    (map.current.getSource("places") as GeoJSONSource).setData(
      data
        ? {
            ...data,
            features: data.features.map((feature) => ({
              ...feature,
              properties: {
                ...feature.properties,
                category_icon: `category-${categoryVisual(feature.properties?.category_icon, feature.properties?.category).key}`,
              },
            })),
          }
        : {
            type: "FeatureCollection",
            features: places.map((p) => ({
              type: "Feature",
              geometry: {
                type: "Point",
                coordinates: [p.longitude, p.latitude],
              },
              properties: {
                id: p.id,
                category_icon: `category-${categoryVisual(p.category_icon, p.category).key}`,
              },
            })),
          },
    );
  }, [data, places, ready]);
  useEffect(() => {
    if (!ready || initial.serverClusters) return;
    const source = map.current?.getSource("places") as GeoJSONSource | undefined;
    if (!source || source.getClusterOptions().cluster === clustered) return;
    let cancelled = false;
    void source.setClusterOptions({ cluster: clustered }).catch((cause) => {
      if (cancelled) return;
      console.error("Map clustering update failed", cause);
      setError("Не удалось изменить группировку домов. Обновите страницу.");
    });
    return () => { cancelled = true; };
  }, [clustered, ready, initial]);
  useEffect(() => {
    const m = map.current;
    if (ready && m?.getLayer("points")) {
      const selectedSize = (size: number): maplibregl.ExpressionSpecification => [
        "case", ["==", ["get", "id"], selected ?? -1], size * 1.2, size,
      ];
      if (initial.markerMode === "renovation") {
        m.setPaintProperty("points", "circle-radius", selectedSize(8));
      } else m.setLayoutProperty("points", "icon-size", clustered ? selectedSize(1) : [
        "interpolate", ["linear"], ["zoom"],
        3, selectedSize(0.3),
        8, selectedSize(0.5),
        12, selectedSize(0.8),
        15, selectedSize(1),
      ]);
      const selectedRadius = (radius: number): maplibregl.ExpressionSpecification => [
        "case", ["==", ["get", "id"], selected ?? -1], radius, 0,
      ];
      m.setPaintProperty("point-selection", "circle-radius", clustered ? selectedRadius(initial.markerMode === "renovation" ? 13 : 23) : [
        "interpolate", ["linear"], ["zoom"],
        3, selectedRadius(7),
        8, selectedRadius(11.5),
        12, selectedRadius(18.4),
        15, selectedRadius(23),
      ]);
      m.setPaintProperty("point-selection", "circle-stroke-width", [
        "case",
        ["==", ["get", "id"], selected ?? -1],
        2,
        0,
      ]);
    }
  }, [selected, ready, clustered, initial]);
  useEffect(() => {
    if (!ready || !map.current || !focusBounds || dragging.current) return;
    const [west, south, east, north] = focusBounds;
    map.current.fitBounds(
      [
        [west, south],
        [east, north],
      ],
      { padding: 48, maxZoom: 14, duration: 650 },
    );
  }, [focusBounds, ready]);
  return (
    <div className="map-wrap">
      <div ref={root} className="map-canvas" />
      {showLabel && <div className="map-label">
        {onClusterChange ? (
          <button type="button" className="map-cluster-toggle"
            aria-label="Группировка мест" aria-pressed={clustered}
            title={clustered ? "Отключить группировку" : "Включить группировку"}
            onClick={() => onClusterChange(!clustered)}>
            <Layers size={16} aria-hidden="true" />
          </button>
        ) : <Layers size={14} aria-hidden="true" />}
        {labelText || "КАРТА ОБЪЕКТОВ"} <span>•</span> {data?.total ?? places.length} в области
      </div>}
      {error && (
        <div className="map-error" role="status">
          <Crosshair size={28} />
          <strong>Карта недоступна</strong>
          <p>{error}</p>
        </div>
      )}
      <div className={locationError && !locationError.startsWith("Местоположение определено") ? "map-hint" : "sr-only"} role="status" data-testid="map-location-status">
        {locationError || pointHint || "Двойной щелчок — поиск рядом с точкой"}
      </div>
    </div>
  );
}
