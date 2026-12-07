! Driver around the Mars Climate Database v6.2 call_mcd, for tools/mcd_local.py.
! Reads one snapshot request from stdin and writes a CSV (lat, lon, T, Ps, H2O column, H2O vmr) to stdout.
!   line 1: path to the MCD data folder (with trailing slash)
!   line 2: ls  localtime  zalt_m  hires  scenario
!   line 3: latmin latmax latstep lonmin lonmax lonstep
! Column names match what parsers/mcd.py recognises (same as the web fetcher's output).
program mcd_local
  use MCD
  implicit none
  character(len=100) :: dset
  integer :: hires, scena, i, j, nlat, nlon, ier, k, zkey, datekey, perturkey
  double precision :: ls
  real :: lt, zalt, lat, lon, latmin, latmax, latstep, lonmin, lonmax, lonstep
  real :: pres, dens, temp, zonwind, merwind, meanvar(5), extvar(100), seedout, seedin, gwlength
  integer :: extvarkeys(100)

  read(*,'(a)') dset
  read(*,*) ls, lt, zalt, hires, scena
  read(*,*) latmin, latmax, latstep, lonmin, lonmax, lonstep
  nlat = nint((latmax - latmin) / latstep) + 1
  nlon = nint((lonmax - lonmin) / lonstep) + 1
  zkey = 3            ! height above the local surface
  datekey = 1         ! Mars date: Ls and local time
  perturkey = 1       ! no perturbation
  seedin = 0.; gwlength = 0.
  extvarkeys = 0
  write(*,'(a)') 'lat,lon,Temperature (K),Surface pressure (Pa),Water vapor column (kg/m2),Water vapor vol. mixing ratio (mol/mol)'
  do i = 0, nlat - 1
    lat = latmin + i * latstep
    do j = 0, nlon - 1
      lon = lonmin + j * lonstep
      call call_mcd(zkey, zalt, lon, lat, hires, datekey, ls, lt, dset, scena, &
                    perturkey, seedin, gwlength, extvarkeys, &
                    pres, dens, temp, zonwind, merwind, meanvar, extvar, seedout, ier)
      if (ier == 0) then
        write(*,'(f8.3,",",f8.3,",",es13.6,",",es13.6,",",es13.6,",",es13.6)') lat, lon, temp, extvar(15), extvar(47), extvar(48)
      else
        write(*,'(f8.3,",",f8.3,",,,,")') lat, lon
      end if
    end do
  end do
end program mcd_local
