# deployment

The host side of Voice Code on nuc15. For the installation steps, see [INSTRUCTIONS.md](../INSTRUCTIONS.md). For the design, see [sdd/DESIGN.md](../sdd/DESIGN.md), section 9.

| File | Contents |
| --- | --- |
| [nuc15_changes.md](nuc15_changes.md) | Each change to the OS of nuc15, and how to undo it. |
| [install_units.sh](install_units.sh) | Install the systemd start units of both launchers. It shows the units and asks first. Needs sudo. |
| [remove_units.sh](remove_units.sh) | Stop and remove the start units. Needs sudo. |
| [launcher.sh](launcher.sh) | The launcher loop on the host, for both parts. The `run.sh` of each component calls it. |

Run the unit scripts by hand, only when you decide (SRS.md, REQ-070).
