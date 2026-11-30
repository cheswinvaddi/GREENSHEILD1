import { Caveat } from "@/components/ui/caveat";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";

const dataSources = [
  {
    title: "Landsat 8 and Landsat 9",
    detail:
      "Collection 2 Level-2 surface temperature and surface-reflectance products provide the four 2025 observations used in the temporal heat analysis.",
  },
  {
    title: "Sentinel-2 Level-2A",
    detail:
      "Surface reflectance imagery supports the existing NDVI, NDBI, NDWI and land-cover products.",
  },
  {
    title: "ESA WorldCover 2021",
    detail:
      "Reference labels used in the exploratory five-class land-cover training and evaluation. These labels predate the 2025 satellite imagery.",
  },
  {
    title: "GHMC boundaries",
    detail:
      "Municipal, ward and zone boundary datasets provide the geographic framework for clipping and ward summaries.",
  },
];

const methods = [
  {
    number: "01",
    title: "Satellite processing",
    text: "Validated surface-temperature and spectral-index rasters are prepared in the project’s projected EPSG:32644 analysis grid.",
  },
  {
    number: "02",
    title: "Spatial classification",
    text: "A Random Forest model assigns five exploratory land-cover classes using spatially separated training and validation samples.",
  },
  {
    number: "03",
    title: "Heat screening",
    text: "Scene-relative anomalies and documented thresholds identify hotspots; four acquisition dates are used to describe limited-period persistence.",
  },
  {
    number: "04",
    title: "Planning screens",
    text: "A transparent weighted overlay and rule-based recommendations highlight areas for further investigation; scenario outputs allocate hypothetical coverage.",
  },
];

export default function AboutPage() {
  return (
    <div>
      <PageHeader
        title="About GREEN SHIELD"
        description="A geospatial environmental intelligence project for exploring urban surface heat patterns and evidence-based cooling opportunities in Hyderabad, Telangana."
      />

      <div className="grid gap-5 xl:grid-cols-[1.4fr_0.8fr]">
        <Panel
          title="Understanding the Urban Heat Island effect"
          description="Why spatial surface observations can support urban planning."
        >
          <div className="space-y-4 text-sm leading-7 text-slate-600">
            <p>
              Urban areas can be warmer than nearby rural settings because buildings,
              roads and other impervious surfaces absorb and store solar energy, while
              reduced vegetation can limit shade and evapotranspiration. The magnitude
              and pattern vary with weather, season, time of day, land cover and urban
              form.
            </p>
            <p>
              GREEN SHIELD brings satellite-derived land surface temperature,
              vegetation and built-up indicators, land-cover classes and municipal
              boundaries into one exploratory interface. The outputs are intended to
              inform spatial review and prioritize questions for local verification.
            </p>
          </div>
        </Panel>
        <Panel title="Project scope" description="Study area and product intent.">
          <dl className="space-y-4">
            <div>
              <dt className="text-xs font-medium text-slate-500">Study area</dt>
              <dd className="mt-1 text-sm font-semibold text-slate-800">
                Greater Hyderabad Municipal Corporation, Telangana, India
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-500">Analysis period</dt>
              <dd className="mt-1 text-sm font-semibold text-slate-800">
                Four Landsat observations in April–May 2025
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-slate-500">Spatial reference</dt>
              <dd className="mt-1 text-sm font-semibold text-slate-800">
                EPSG:32644 projected analysis products
              </dd>
            </div>
          </dl>
        </Panel>
      </div>

      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <Panel title="Data sources" description="Source datasets used by the existing analysis pipeline.">
          <div className="space-y-4">
            {dataSources.map((source) => (
              <div className="border-b border-slate-100 pb-4 last:border-0 last:pb-0" key={source.title}>
                <h3 className="text-sm font-semibold text-slate-800">{source.title}</h3>
                <p className="mt-1 text-sm leading-6 text-slate-600">{source.detail}</p>
              </div>
            ))}
          </div>
        </Panel>
        <Panel title="Analysis workflow" description="Existing project phases surfaced by this frontend.">
          <ol className="space-y-4">
            {methods.map((method) => (
              <li className="flex gap-3" key={method.number}>
                <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-emerald-50 text-xs font-bold text-emerald-900">
                  {method.number}
                </span>
                <div>
                  <h3 className="text-sm font-semibold text-slate-800">{method.title}</h3>
                  <p className="mt-1 text-sm leading-6 text-slate-600">{method.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </Panel>
      </div>

      <div className="mt-5">
        <Panel title="Technology stack" description="Application and analytical components.">
          <div className="grid gap-4 sm:grid-cols-3">
            <TechGroup
              heading="Frontend"
              items="Next.js App Router · TypeScript · Tailwind CSS · Leaflet · Recharts"
            />
            <TechGroup
              heading="Backend"
              items="Python · FastAPI · Pydantic · Rasterio · GeoPandas"
            />
            <TechGroup
              heading="Spatial database"
              items="PostgreSQL · PostGIS · SQLAlchemy · GeoAlchemy2 · Alembic"
            />
          </div>
        </Panel>
      </div>

      <div className="mt-5 space-y-4">
        <Caveat title="Important scientific limitations">
          Satellite land surface temperature measures the radiometric temperature of the surface at the satellite overpass; it is not air temperature or a direct measure of human thermal exposure. Only four Landsat observations are available, so the project does not estimate long-term trends or seasonality. The land-cover classification is exploratory and has weak class-level precision for bare land and agriculture. The susceptibility overlay is not ground-truth validated and is not a human heat-risk prediction. Recommendation locations are screens, not verified parcels. Scenario outputs are hypothetical coverage allocations without calibrated temperature reductions.
        </Caveat>
        <Caveat title="Interpretation and responsible use">
          Correlations among temperature and spectral indicators do not establish causation. Coverage gaps, clouds, spatial resolution, boundary alignment, reference-year mismatch and classification error should be considered before applying outputs to operational decisions. Use local field assessment and expert review for planning or intervention design.
        </Caveat>
      </div>
    </div>
  );
}

function TechGroup({ heading, items }: { heading: string; items: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
      <h3 className="text-sm font-semibold text-slate-800">{heading}</h3>
      <p className="mt-2 text-sm leading-6 text-slate-600">{items}</p>
    </div>
  );
}
