"""REST endpoints consumed by the Nodes side panel."""
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request

from app.models.node_configuration import (
    ApplyAllInput, ApplyAllResponse, NodeConfig, NodeConfigurationList,
    NodeConfigurationResponse, NodeRolesInput, NodeRolesResponse,
    SaveNodeConfigurationResponse,
)
from app.node.configuration_service import NodeConfigurationService

router = APIRouter(prefix="/nodes", tags=["node"])
NodeId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]


def get_service(request: Request) -> NodeConfigurationService:
    return request.app.state.node_configuration_service


@router.get("", response_model=NodeConfigurationList)
async def list_nodes(service: NodeConfigurationService = Depends(get_service)):
    return NodeConfigurationList(nodes=await service.list())


@router.post("/config/apply-all", response_model=ApplyAllResponse)
async def apply_all_nodes(
    data: ApplyAllInput, service: NodeConfigurationService = Depends(get_service)
):
    return ApplyAllResponse(nodes=await service.apply_all(data.settings))


@router.put("/roles", response_model=NodeRolesResponse)
async def update_node_roles(
    data: NodeRolesInput, service: NodeConfigurationService = Depends(get_service)
):
    nodes = await service.update_roles(data.nodes)
    return NodeRolesResponse(nodes=nodes)


@router.post("/rescan", response_model=NodeConfigurationList)
async def rescan_nodes(service: NodeConfigurationService = Depends(get_service)):
    return NodeConfigurationList(nodes=await service.rescan())


@router.get("/{node_id}", response_model=NodeConfigurationResponse)
async def read_node(
    node_id: NodeId, service: NodeConfigurationService = Depends(get_service)
):
    return await service.get(node_id)


@router.put("/{node_id}/config", response_model=SaveNodeConfigurationResponse)
async def save_node_config(
    node_id: NodeId,
    data: NodeConfig,
    service: NodeConfigurationService = Depends(get_service),
):
    return await service.save_config(node_id, data)
