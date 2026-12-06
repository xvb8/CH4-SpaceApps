# Fine grid (coarse-to-fine) notes

Branch for refining the Earth candidate grid below 2.5 degrees.

Idea: run the normal 2.5 degree pass, then refine the top candidates on finer cells (1 degree, then 0.5 or 0.25 degree).

Open points:
- Refine the Earth side only. The Mars climate and composition layers (MCD 10 x 20 deg, GRS 5 deg, MCS 5 deg bins) cannot support finer Mars cells.
- Precompute finer Earth tiles offline and load them on demand. Live fetching from the browser is not practical for ERA5 or Earthdata.
- Keep min/max of the fine values inside each 2.5 degree cell so the existing pruned search bounds stay valid.
