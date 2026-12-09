// One perforated panel, 100 × 52 × 6 mm.
// The two regions overlap by 4 mm. Their internal faces disappear in the union.
$fn = 80;
module panel(radius) {
    difference() {
        translate([-26,-26,0]) cube([52,52,6]);
        for (x=[-15,0,15], y=[-15,0,15]) {
            translate([x,y,-1]) cylinder(h=8,r=radius);
            translate([x,y,4]) cylinder(h=3,r1=radius,r2=radius+2);
        }
    }
}
union() {
    translate([-24,0,0]) panel(4);
    translate([24,0,0]) panel(5);
}
