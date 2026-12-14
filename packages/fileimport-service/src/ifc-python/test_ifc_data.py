import ifcopenshell
import ifcopenshell.api
from specklepy.objects import Base

from ifc_data import add_ifc_data, extract_data_associations


def run(f, usecase, **kwargs):
    return ifcopenshell.api.run(usecase, f, **kwargs)


def model():
    f = ifcopenshell.file(schema="IFC4")
    run(f, "root.create_entity", ifc_class="IfcProject", name="P")
    wall = run(f, "root.create_entity", ifc_class="IfcWall", name="W")
    wall_type = run(f, "root.create_entity", ifc_class="IfcWallType", name="WT")
    run(f, "type.assign_type", related_objects=[wall], relating_type=wall_type)
    return f, wall, wall_type


def associate_material(f, element, *names):
    materials = [f.createIfcMaterial(n) for n in names]
    f.createIfcRelAssociatesMaterial(
        ifcopenshell.guid.new(), None, None, None, (element,), f.createIfcMaterialList(materials)
    )


def classify(f, element, system, code, name):
    classification = f.createIfcClassification(Name=system)
    reference = f.createIfcClassificationReference(
        Identification=code, Name=name, ReferencedSource=classification
    )
    f.createIfcRelAssociatesClassification(
        ifcopenshell.guid.new(), None, None, None, (element,), reference
    )


def test_type_values_apply_and_element_values_win():
    f, wall, wall_type = model()
    associate_material(f, wall_type, "Brick", "Plaster", "Brick")
    classify(f, wall_type, "Uniformat", "B2010", "Exterior Walls")
    classify(f, wall, "Uniformat", "C1010", "Partitions")
    assert extract_data_associations(wall) == {
        "IFC Material": {"Name": "Brick; Plaster"},
        "Classification Uniformat": {
            "Classification": "Uniformat",
            "Name": "Partitions",
            "Reference": "C1010",
        },
    }


def test_nested_elements_are_updated():
    f, wall, _ = model()
    associate_material(f, wall, "Concrete")
    child = Base(applicationId=wall.GlobalId)
    child["properties"] = {"Attributes": {}}
    root = Base()
    level = Base()
    level["@elements"] = [child]
    root["elements"] = [level]
    assert add_ifc_data(root, f) == 1
    assert child["properties"]["IFC Material"] == {"Name": "Concrete"}
