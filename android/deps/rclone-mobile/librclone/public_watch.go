package main

import "C"

import "github.com/OpenMinis/minis-rclone/publicwatch"

// PeacockPublicGET returns a JSON string released with MinisRcloneFreeString.
//
//export PeacockPublicGET
func PeacockPublicGET(kind, target, url *C.char) *C.char {
	return C.CString(publicwatch.Get(C.GoString(kind), C.GoString(target), C.GoString(url)))
}
