// Rounded mounting plate, 60 x 40 x 6 mm.
include <dimensions.scad>
$fn = 72;
module corners() {
    for (x = [-24,24], y = [-14,14]) translate([x,y]) children();
}
difference() {
    hull() corners() cylinder(r=6,h=thickness);
    translate([0,0,-1]) {
        cylinder(d=20,h=thickness+2);
        corners() cylinder(d=hole,h=thickness+2);
    }
}
