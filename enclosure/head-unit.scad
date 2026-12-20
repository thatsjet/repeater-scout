// Repeater Scout head unit enclosure: a first concept, for review.
//
// Four 30 mm arcade buttons, two each side of a 2.0 in screen (the G1 layout),
// the screen set back in a flared tunnel under a sun hood to keep glare off it,
// a back plate with the AMPS hole pattern for a RAM 1 in ball, and room behind
// the panel for the buttons' terminals and the Omnibus's jumper wires.
//
// Every size is a named setting. "Drawing" values come from a maker's drawing,
// "listing" values from a shop listing, and "guess" values wait for a measurement
// (the Pico Omnibus arrives 2026-12-22).
//
// Render a view:  openscad -o front.png --camera=0,0,0,60,0,25,420 head-unit.scad
// Print parts:    set PART below to "shell", "back" or "hood" and export STL.

PART = "assembly";          // assembly | section | shell | back | hood

/* [Arcade button, Adafruit 3491 drawing] */
btn_bezel_d   = 33.3;       // drawing
btn_thread_d  = 28;         // drawing: M28 x 2
btn_hole_d    = 28.6;       // a little over the thread; Adafruit asks for a 30 mm hole, which the bezel covers
btn_behind    = 28.6 + 4.7; // drawing: thread plus terminals, behind the panel
btn_wiring    = 12;         // guess: 2.8 mm spade connectors and the wire bend
btn_nut_d     = 38;         // guess: the nut's widest point, for spacing

/* [Screen, Pimoroni Display Pack 2.0] */
pack_w        = 56;         // listing, approximate
pack_h        = 35;         // listing, approximate
pack_t        = 11;         // listing, approximate
view_w        = 40.8;       // listing: the picture
view_h        = 30.6;       // listing
view_margin   = 1.0;        // the window shows this much past the picture

/* [Recess and hood] */
recess        = 12;         // front of the panel to the screen's glass
flare         = 28;         // degrees the tunnel's sides open out toward you
hood_reach    = 28;         // how far the hood sticks out over the screen
hood_drop     = 0;          // 0: a flat brim; more slopes it down at the front

/* [Box] */
wall          = 2.4;
corner_r      = 6;
gap           = 6;          // between the tunnel and a button, and a button and the edge
btn_pitch_v   = 42;         // button centre to centre, up and down
depth         = btn_behind + btn_wiring + wall + 2;

/* [Mount: AMPS pattern for a RAM 1 in ball plate] */
amps_x        = 30;         // AMPS: 30 x 38 mm, four holes
amps_y        = 38;
amps_hole_d   = 4.5;        // for M4 or #8 screws
back_screw_d  = 2.9;        // the back plate's screws, self-tapping M3 into bosses

/* [Cable and buzzer] */
cable_d       = 6;          // micro-USB cable, through a strain-relief slot
buzzer_holes  = 7;

// Derived
win_w   = view_w + 2 * view_margin;
win_h   = view_h + 2 * view_margin;
out_w   = win_w + 2 * recess * tan(flare);
out_h   = win_h + 2 * recess * tan(flare);
btn_x   = out_w / 2 + gap + btn_bezel_d / 2;
W       = 2 * (btn_x + btn_bezel_d / 2 + gap);
H       = max(out_h, btn_pitch_v + btn_bezel_d) + 2 * gap;
$fn     = 72;

module rounded_box(w, h, d, r) {
    hull() for (x = [-w/2 + r, w/2 - r], y = [-h/2 + r, h/2 - r]) translate([x, y, 0]) cylinder(r = r, h = d);
}

module tunnel() {   // from the screen's glass (z = -recess) out to the panel's front (z = 0)
    hull() {
        translate([0, 0, -recess]) linear_extrude(0.01) square([win_w, win_h], center = true);
        translate([0, 0, 0.01]) linear_extrude(0.01) square([out_w, out_h], center = true);
    }
}

module button_spots() {
    for (sx = [-1, 1], sy = [-1, 1]) translate([sx * btn_x, sy * btn_pitch_v / 2, 0]) children();
}

// The shell: front panel and walls, open at the back. z = 0 is the panel's front face.
module shell() {
    difference() {
        translate([0, 0, -depth]) rounded_box(W, H, depth, corner_r);
        translate([0, 0, -depth - 1]) rounded_box(W - 2 * wall, H - 2 * wall, depth + 1 - wall, corner_r - wall);
        translate([0, 0, -wall - 0.01]) scale([1, 1, 1]) tunnel_cut();
        button_spots() translate([0, 0, -wall - 1]) cylinder(d = btn_hole_d, h = wall + 2);
        // cable out of the bottom, near the back, as a slot so the plug can pass before the back goes on
        translate([W / 2 - 25, -H / 2 - 1, -depth - 0.01]) cube([cable_d, wall + 2, depth * 0.45]);
        // buzzer holes in the bottom, under the screen
        for (i = [0:buzzer_holes - 1]) translate([(i - (buzzer_holes - 1) / 2) * 4, -H / 2 - 1, -depth / 2]) rotate([-90, 0, 0]) cylinder(d = 2, h = wall + 2);
    }
    // the tunnel's walls, from the panel back to the glass
    difference() {
        translate([0, 0, -recess]) linear_extrude(recess) offset(r = wall) square([out_w, out_h], center = true);
        tunnel_cut_full();
        translate([0, 0, -recess - 1]) linear_extrude(recess - wall + 1) difference() {
            square([out_w + 2 * wall + 1, out_h + 2 * wall + 1], center = true);
            offset(r = wall) square([out_w, out_h], center = true);
        }
    }
    // screw bosses for the back plate, in the corners
    for (x = [-W/2 + corner_r + 2, W/2 - corner_r - 2], y = [-H/2 + corner_r + 2, H/2 - corner_r - 2])
        translate([x, y, -depth]) difference() { cylinder(d = 7, h = depth - wall); translate([0, 0, -1]) cylinder(d = back_screw_d - 0.4, h = 14); }
}

module tunnel_cut()      { translate([0, 0, wall]) tunnel(); }
module tunnel_cut_full() { translate([0, 0, 0.001]) hull() { tunnel(); translate([0, 0, -recess - 0.5]) linear_extrude(0.5) square([win_w, win_h], center = true); } }

// The back plate, with the AMPS holes for a RAM ball plate.
module back() {
    difference() {
        rounded_box(W - 2 * wall - 0.4, H - 2 * wall - 0.4, wall, corner_r - wall);
        for (x = [-amps_x / 2, amps_x / 2], y = [-amps_y / 2, amps_y / 2]) translate([x, y, -1]) cylinder(d = amps_hole_d, h = wall + 2);
        for (x = [-W/2 + corner_r + 2, W/2 - corner_r - 2], y = [-H/2 + corner_r + 2, H/2 - corner_r - 2])
            translate([x, y, -1]) cylinder(d = back_screw_d + 0.3, h = wall + 2);
    }
}

// The hood: a brim over the screen, screwed to the top of the shell. Printed on its own,
// so the shell can print face down with a clean front.
module hood() {
    hw = out_w + 2 * wall;      // just the screen: the top buttons stay clear for a thumb
    translate([-hw / 2, H / 2 - wall, 0]) cube([hw, wall, hood_reach * 0.0 + 0.01]);
    hull() {
        translate([-hw / 2, H / 2 - wall, 0]) cube([hw, wall, 0.01]);
        translate([-hw / 2, H / 2 - wall - hood_drop, hood_reach]) cube([hw, wall, 0.01]);
    }
    for (sx = [-1, 1]) hull() {   // cheeks down each side of the tunnel
        translate([sx * hw / 2 - (sx > 0 ? wall : 0), H / 2 - out_h * 0.55, 0]) cube([wall, out_h * 0.55, 0.01]);
        translate([sx * hw / 2 - (sx > 0 ? wall : 0), H / 2 - wall - hood_drop, hood_reach]) cube([wall, wall, 0.01]);
    }
}

// Stand-ins for the parts, to see the fit.
module parts() {
    color("royalblue", 0.9) translate([0, 0, -recess - pack_t]) translate([-pack_w / 2, -pack_h / 2, 0]) cube([pack_w, pack_h, pack_t]);
    color("black") translate([0, 0, -recess]) linear_extrude(0.2) square([view_w, view_h], center = true);
    button_spots() {
        color("white", 0.9) translate([0, 0, 0]) cylinder(d = btn_bezel_d, h = 4.7);
        color("gold", 0.8) translate([0, 0, 4.7]) cylinder(d = 22.65, h = 4.85);
        color("dimgray") translate([0, 0, -btn_behind]) cylinder(d = btn_thread_d, h = btn_behind);
    }
}

if (PART == "shell") rotate([180, 0, 0]) shell();
else if (PART == "back") back();
else if (PART == "hood") rotate([-90, 0, 0]) hood();
else if (PART == "section") rotate([90, 0, 0]) difference() { assembly(); translate([-W, 0, -200]) cube([2 * W, H, 400]); }
else rotate([90, 0, 0]) assembly();      // standing up, screen toward -y, as on the dash

module assembly() {
    color("dimgray", 0.95) shell();
    color("gray", 0.95) translate([0, 0, -depth - wall - 0.2]) back();
    color("darkslategray", 0.95) hood();
    parts();
    // the Omnibus's jumper plugs beside the pack, rising toward the panel (guess until it arrives)
    color("orange", 0.8) translate([pack_w / 2 + 3, -pack_h / 2, -recess - pack_t - 4]) cube([14, pack_h, 18]);
}
echo(str("Outside: ", W, " wide, ", H, " tall, ", depth + wall, " deep, plus a ", hood_reach, " mm hood"));
