! Local Mars Climate Database (MCD 6.2) snapshot writer for the CH4-SpaceApps mcd layer.
!
! Writes one CSV per (Ls, local time) in the same format tools/mcd_fetch.py --grid writes, so
! parsers/mcd.py reads it unchanged. The four quantities and the query settings match the web
! fetcher: temperature 10 m above the local surface, surface pressure, water-vapour column and
! water-vapour mixing ratio, high-resolution mode on, dust scenario 1, no perturbations.
!
! Build (WSL / Linux, see tools/mcd_local_build.sh):
!   gfortran MCD.F90 mcd_local.f90 $(nf-config --fflags) $(nf-config --flibs) -o mcd_local
!
! Usage:  mcd_local <data dir, ends with /> <Ls deg> <local time h> <step deg | 0> <out.csv | -> [all]
!   step > 0 : write the cell centres of a regular grid (-90+step/2 ... , -180+step/2 ...)
!   step = 0 : read "lat lon" pairs from standard input instead
!   all      : request every extra variable from the start (slower). Not normally needed: if the
!              selective request comes back as zeros (some MCD builds only fill the extras when all
!              are requested) the driver notices on the first point and switches to "all" by itself.
program mcd_local
  use MCD
  use, intrinsic :: iso_fortran_env, only: error_unit
  implicit none

  character(len=512) :: arg, outpath
  character(len=100) :: dset
  integer :: zkey, hireskey, datekey, scena, perturkey, ier, i, j, nlat, nlon, u, ios
  integer :: extvarkeys(100), nbad, ntot
  real :: z, lon, lat, localtime, seedin, gwlength
  real :: pres, dens, temp, zonwind, merwind, meanvar(5), extvar(100), seedout
  double precision :: ls
  real :: step
  logical :: allvars, tostdout, frompairs

  if (command_argument_count() < 5) then
     write(*,*) 'usage: mcd_local <data dir/> <Ls> <local time> <step|0> <out.csv|-> [all]'
     stop 2
  end if

  call get_command_argument(1, arg)
  if (len_trim(arg) > 100) then
     write(*,*) 'ERROR: MCD data path is longer than 100 characters; copy the data to a shorter path.'
     stop 2
  end if
  dset = trim(arg)
  call get_command_argument(2, arg); read(arg, *) ls
  call get_command_argument(3, arg); read(arg, *) localtime
  call get_command_argument(4, arg); read(arg, *) step
  call get_command_argument(5, outpath)
  allvars = .false.
  if (command_argument_count() >= 6) then
     call get_command_argument(6, arg)
     allvars = (trim(arg) == 'all')
  end if
  tostdout = (trim(outpath) == '-')
  frompairs = (step <= 0.0)

  ! query settings (same as tools/mcd_fetch.py defaults)
  zkey = 3            ! height above the local surface
  z = 10.0            ! metres
  hireskey = 1
  datekey = 1         ! Mars date: Ls + local true solar time
  scena = 1           ! climatology, average solar EUV
  perturkey = 1
  seedin = 0.0
  gwlength = 0.0

  extvarkeys = 0
  if (allvars) then
     extvarkeys = 1
  else
     extvarkeys(14) = 1   ! surface temperature
     extvarkeys(15) = 1   ! surface pressure (high resolution)
     extvarkeys(47) = 1   ! water vapour column
     extvarkeys(48) = 1   ! water vapour volume mixing ratio
  end if

  if (tostdout) then
     u = 6
  else
     open(newunit=u, file=trim(outpath), status='replace', action='write', iostat=ios)
     if (ios /= 0) then
        write(*,*) 'ERROR: cannot open ', trim(outpath)
        stop 2
     end if
  end if
  write(u,'(a)') 'lat,lon,Temperature (K),Surface pressure (Pa),Water vapor column (kg/m2),' // &
                 'Water vapor vol. mixing ratio (mol/mol)'

  nbad = 0
  ntot = 0
  if (frompairs) then
     do
        read(*, *, iostat=ios) lat, lon
        if (ios /= 0) exit
        call one_point()
     end do
  else
     nlat = nint(180.0 / step)
     nlon = nint(360.0 / step)
     do i = 1, nlat
        lat = -90.0 + step / 2.0 + (i - 1) * step
        do j = 1, nlon
           lon = -180.0 + step / 2.0 + (j - 1) * step
           call one_point()
        end do
        if (.not. tostdout .and. (mod(i, 8) == 0 .or. i == nlat)) then
           write(*, '(a,i4,a,i4,a,f7.1,a,f5.1)') '  row ', i, ' /', nlat, '   Ls', ls, '  LT', localtime
           flush(6)
        end if
     end do
  end if

  if (.not. tostdout) close(u)
  if (.not. tostdout) write(*,'(a,i8,a,i8,a)') '  done: ', ntot, ' points,', nbad, ' failed'

contains

  character(len=24) function num(x, fmt)
    real, intent(in) :: x
    character(len=*), intent(in) :: fmt
    character(len=24) :: s
    write(s, fmt) x
    num = adjustl(s)
  end function num

  subroutine query()
    call call_mcd(zkey, z, lon, lat, hireskey, datekey, ls, localtime, dset, scena, &
                  perturkey, seedin, gwlength, extvarkeys,                          &
                  pres, dens, temp, zonwind, merwind, meanvar, extvar, seedout, ier)
  end subroutine query

  subroutine one_point()
    ntot = ntot + 1
    call query()
    if (ier == 0 .and. .not. allvars .and. extvar(15) <= 0.0) then
       ! surface pressure is never 0 on Mars: the selective request was ignored, so ask for everything
       allvars = .true.
       extvarkeys = 1
       write(error_unit, '(a)') '  note: selective extra-variable request returned 0; switching to all (slower)'
       call query()
    end if
    if (ier /= 0) then
       nbad = nbad + 1
       write(u,'(a)') trim(num(lat,'(f8.3)')) // ',' // trim(num(lon,'(f9.3)')) // ',,,,'
    else
       write(u,'(a)') trim(num(lat,'(f8.3)')) // ',' // trim(num(lon,'(f9.3)')) // ',' // &
            trim(num(temp,'(es13.6)')) // ',' // trim(num(extvar(15),'(es13.6)')) // ',' // &
            trim(num(extvar(47),'(es13.6)')) // ',' // trim(num(extvar(48),'(es13.6)'))
    end if
  end subroutine one_point

end program mcd_local
