"""
IFC materials and classifications as element properties.

speckleifc in specklepy 2026.8.1 reads property sets only, so the material and
classification associations are lost. The extraction functions below are taken
from speckleifc/property_extraction.py of specklepy 2026.9.3 (Apache-2.0,
https://github.com/specklesystems/specklepy), so that the property names match
upstream: "IFC Material" and "Classification <system>". Drop this module once
the service runs a speckleifc that does this itself.
"""
from ifcopenshell.entity_instance import entity_instance
from ifcopenshell.util.element import get_type
from specklepy.objects import Base


def add_ifc_data(root: Base, ifc_file) -> int:
    """Adds the properties to every converted element; returns how many got any."""
    extra: dict[str, dict[str, object]] = {}
    for element in ifc_file.by_type("IfcObjectDefinition"):
        if element.is_a("IfcTypeObject"):
            continue
        properties = extract_data_associations(element)
        if properties:
            extra[element.GlobalId] = properties

    added = 0
    stack: list = [root]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
            continue
        if not isinstance(item, Base):
            continue
        for name in ("elements", "@elements"):
            stack.append(getattr(item, name, None))
        properties = getattr(item, "properties", None)
        found = extra.get(getattr(item, "applicationId", None))
        if found and isinstance(properties, dict):
            properties.update(found)
            added += 1
    return added


def extract_data_associations(element: entity_instance) -> dict[str, object]:
    properties: dict[str, object] = {}
    material_name = extract_material_name(element)
    if material_name:
        properties["IFC Material"] = {"Name": material_name}
    for system_name, value in _get_classifications(element, get_type(element)).items():
        properties[f"Classification {system_name}"] = value
    return properties


def extract_material_name(element: entity_instance) -> str | None:
    """The type's assignment applies when the element has none of its own."""
    name = _material_name_from_associations(element)
    if name is not None:
        return name
    ifc_type = get_type(element)
    if ifc_type is not None:
        return _material_name_from_associations(ifc_type)
    return None


def _material_name_from_associations(element: entity_instance) -> str | None:
    for rel in getattr(element, "HasAssociations", None) or []:
        if not rel.is_a("IfcRelAssociatesMaterial"):
            continue
        name = _material_select_name(rel.RelatingMaterial)
        if name:
            return name
    return None


def _material_select_name(material: entity_instance | None) -> str | None:
    """Resolve any ``IfcMaterialSelect`` variant to a single display name. Layered
    and constituent materials (walls, slabs, ...) commonly carry more than one
    constituent material; those are joined so nothing is silently dropped, mirroring
    how Revit surfaces a compound structure's "IFC Material" as one delimited value.
    """
    if material is None:
        return None

    if material.is_a("IfcMaterial"):
        return material.Name or None

    if material.is_a("IfcMaterialList"):
        names = [m.Name for m in material.Materials or [] if m.Name]
        return _join_names(names)

    if material.is_a("IfcMaterialConstituentSet"):
        names = [
            c.Material.Name
            for c in material.MaterialConstituents or []
            if c.Material is not None and c.Material.Name
        ]
        return _join_names(names)

    if material.is_a("IfcMaterialLayerSetUsage"):
        return _material_select_name(material.ForLayerSet)

    if material.is_a("IfcMaterialLayerSet"):
        names = [
            layer.Material.Name
            for layer in material.MaterialLayers or []
            if layer.Material is not None and layer.Material.Name
        ]
        return _join_names(names)

    if material.is_a("IfcMaterialProfileSetUsage"):
        return _material_select_name(material.ForProfileSet)

    if material.is_a("IfcMaterialProfileSet"):
        names = [
            profile.Material.Name
            for profile in material.MaterialProfiles or []
            if profile.Material is not None and profile.Material.Name
        ]
        return _join_names(names)

    return None


def _join_names(names: list[str]) -> str | None:
    # de-dupe while preserving order — a uniform layer set otherwise repeats itself
    seen: dict[str, None] = dict.fromkeys(names)
    return "; ".join(seen) or None


def _get_classifications(
    element: entity_instance, ifc_type: entity_instance | None
) -> dict[str, dict[str, str]]:
    """One entry per classification system; the element's own wins over its type's."""
    result: dict[str, dict[str, str]] = {}
    if ifc_type is not None:
        result.update(_classifications_from_associations(ifc_type))
    result.update(_classifications_from_associations(element))
    return result


def _classifications_from_associations(
    element: entity_instance,
) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for rel in getattr(element, "HasAssociations", None) or []:
        if not rel.is_a("IfcRelAssociatesClassification"):
            continue
        entry = _classification_entry(rel.RelatingClassification)
        if entry is not None:
            system_name, value = entry
            result[system_name] = value
    return result


def _classification_entry(
    reference: entity_instance | None,
) -> tuple[str, dict[str, str]] | None:
    if reference is None:
        return None

    if reference.is_a("IfcClassificationReference"):
        source = getattr(reference, "ReferencedSource", None)
        system_name = str(
            (getattr(source, "Name", None) if source else None)
            or (reference.Name or "Classification")
        )
        identification = getattr(reference, "Identification", None) or getattr(
            reference, "ItemReference", None
        )
        value: dict[str, str] = {"Classification": system_name}
        if reference.Name:
            value["Name"] = str(reference.Name)
        if identification:
            value["Reference"] = str(identification)
        return (system_name, value) if len(value) > 1 else None

    if reference.is_a("IfcClassification"):
        if not reference.Name:
            return None
        name = str(reference.Name)
        return (name, {"Classification": name})

    return None
