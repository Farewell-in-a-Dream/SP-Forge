// The graph is compiled into normal Engine + UMG blueprint operations. There are
// no runtime plugin classes. Scan results other than matched meshes are local to
// SPDiscover. A menu proxy can have its post process and animation tick disabled.
using PPin=UEdGraphPin*;
using PName=FName;
static const FName ListName(TEXT("SPTargets"));
static const FName ScanName(TEXT("SPDiscover"));
static const FName ApplyName(TEXT("SPApply"));
static const FName DirtyName(TEXT("SPRefresh"));
static const FName DelayName(TEXT("SPAge"));
static const FName PartTargets(TEXT("SPPartTargets"));
static const FName PartActors(TEXT("SPPartActors"));
static const FName PartRemaining(TEXT("SPPartRemaining"));
static const FName NextPartScan(TEXT("SPNextPartScan"));
static const FName AttachParents(TEXT("SPAttachParents"));
static const FName AttachChildren(TEXT("SPAttachChildren"));
static const FName BodyCount(TEXT("SPBody"));
static const FName AltCount(TEXT("SPAlt"));
static const FName CopyCount(TEXT("SPCopies"));
static const FName ShownCount(TEXT("SPShown"));
static const FName ChangedCount(TEXT("SPFixed"));

PPin Inc(FPanelGraph& G,PPin In,PName Key,int X,int Y){
    return G.Set(In,Key,X,Y,G.Math(TEXT("Add_IntInt"),G.Get(Key,X-2,Y+1),X-1,Y+1,nullptr,TEXT("1")));
}
// The array is fixed for the duration of this synchronous traversal. Each nested
// traversal uses an independent index. No accumulated references in the event graph.
template<typename F>
void EachPeer(FPanelGraph& G,PPin In,PPin Array,PName Key,int X,int Y,F Body){
    auto* Start=G.Set(In,Key,X,Y,nullptr,TEXT("0"));
    auto* Id=G.Get(Key,X,Y-1);
    auto* Length=G.Array(TEXT("Array_Length"),Array,X,Y-2)->GetReturnValuePin();
    auto* Test=G.Branch(Start,G.Math(TEXT("Less_IntInt"),Id,X+1,Y-1,Length),X+2,Y);
    auto* Seq=G.Sequence(Test->GetThenPin(),X+3,Y);
    auto* Advance=Inc(G,Seq->GetThenPinGivenIndex(1),Key,X+4,Y+2);
    G.Link(Advance,Test->GetExecPin());
    auto* Value=G.At(Array,Id,X+3,Y-1);
    auto* Valid=G.Branch(Seq->GetThenPinGivenIndex(0),G.Valid(Value,X+4,Y-1),X+5,Y);
    Body(Valid->GetThenPin(),Value);
}
PPin AssetPath(FPanelGraph& G,PPin Mesh,int X,int Y){
    auto* A=G.Call(USkeletalMeshComponent::StaticClass(),TEXT("GetSkeletalMeshAsset"),X,Y,Mesh);
    auto* P=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("GetPathName"),X+1,Y);
    G.Link(A->GetReturnValuePin(),P->FindPinChecked(TEXT("Object")));return P->GetReturnValuePin();
}
PPin SameAsset(FPanelGraph& G,PPin Path,const FString& Package,int X,int Y){
    auto* Test=G.Call(UKismetStringLibrary::StaticClass(),TEXT("EqualEqual_StrStr"),X,Y);
    G.Link(Path,Test->FindPinChecked(TEXT("A")));
    G.Default(Test,TEXT("B"),*(Package+TEXT(".")+FPackageName::GetShortName(Package)));
    return Test->GetReturnValuePin();
}
PPin MatchesRoute(FPanelGraph& G,PPin Mesh,const FSPRoute& R,int X,int Y){
    const FString SlotName=R.First!=INDEX_NONE?SPSettings().FirstBinding(R).FirstSlot:R.ReferenceSlotName;
    const int32 SlotIndex=R.First!=INDEX_NONE?SPSettings().FirstBinding(R).Slots[0]:R.ReferenceSlotIndex;
    auto* Slot=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterialIndex"),X,Y,Mesh);
    G.Default(Slot,TEXT("MaterialSlotName"),*SlotName);
    auto* Match=G.Math(TEXT("EqualEqual_IntInt"),Slot->GetReturnValuePin(),X+1,Y,nullptr,*FString::FromInt(SlotIndex));
    auto* Vis=G.Call(USceneComponent::StaticClass(),TEXT("IsVisible"),X,Y+1,Mesh);
    auto* Path=AssetPath(G,Mesh,X,Y+2);
    PPin Allowed=nullptr;int I=0;
    for(const auto& P:R.Peers){
        auto* Ok=SameAsset(G,Path,P,X+2,Y+2+I);
        Allowed=Allowed?G.Math(TEXT("BooleanOR"),Allowed,X+3,Y+2+I,Ok):Ok;++I;
    }
    // A runtime duplicate can be renamed. Accept it only with the mod-specific
    // generated slot AND sampled/all original + added names at their exact indices.
    const auto& Names=R.SlotNames;
    if((R.First==INDEX_NONE || !SPSettings().FirstBinding(R).Palette()) && !Names.IsEmpty()){
        TArray<int32> SampleSlots;
        if(Names.Num()<=32){
            for(int32 J=0;J<Names.Num();++J)SampleSlots.Add(J);
        }else{
            auto AddSlot=[&](int32 Idx){if(Idx>=0 && Idx<Names.Num())SampleSlots.AddUnique(Idx);};
            AddSlot(0);
            AddSlot(SlotIndex);
            AddSlot(R.ReferenceSlotIndex);
            AddSlot(Names.Num()-1);
            const int32 Steps=32-SampleSlots.Num();
            for(int32 K=1;K<=Steps;++K)AddSlot((K*(Names.Num()-1))/(Steps+1));
            for(int32 J=0;J<Names.Num() && SampleSlots.Num()<32;++J)AddSlot(J);
            SampleSlots.Sort();
        }
        auto* Same=G.Math(TEXT("EqualEqual_IntInt"),G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetNumMaterials"),X,Y+6,Mesh)->GetReturnValuePin(),X+1,Y+6,nullptr,*FString::FromInt(Names.Num()));
        for(int32 SIdx=0;SIdx<SampleSlots.Num();++SIdx){
            const int32 J=SampleSlots[SIdx];
            auto* Look=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterialIndex"),X,Y+7+SIdx,Mesh);
            G.Default(Look,TEXT("MaterialSlotName"),*Names[J]);
            auto* Exact=G.Math(TEXT("EqualEqual_IntInt"),Look->GetReturnValuePin(),X+1,Y+7+SIdx,nullptr,*FString::FromInt(J));
            Same=G.Math(TEXT("BooleanAND"),Same,X+2,Y+7+SIdx,Exact);
        }
        Allowed=G.Math(TEXT("BooleanOR"),Allowed,X+3,Y+5,Same);
    }
    return G.Math(TEXT("BooleanAND"),G.Math(TEXT("BooleanAND"),Vis->GetReturnValuePin(),X+2,Y,Match),X+4,Y,Allowed);
}
PPin Eligible(FPanelGraph& G,PPin Mesh,int X,int Y,bool OwnerOnly=true){
    PPin Any=nullptr;
    for(const auto& R:SPSettings().Routes){
        if(OwnerOnly && R.HostClass.IsEmpty())continue;
        auto* Hit=MatchesRoute(G,Mesh,R,X,Y);
        Any=Any?G.Math(TEXT("BooleanOR"),Any,X+5,Y,Hit):Hit;
        Y+=FMath::Min(R.SlotNames.Num(),32)+10;
    }
    return Any;
}
// IsVisible is only a flag. Authorize input on an actually recent mesh with
// a live, non-hidden owner. Background copies may still inherit saved settings.
PPin LiveBranch(FPanelGraph& G,PPin In,PPin Mesh,int X,int Y,PPin* Miss=nullptr){
    auto* Owner=G.Call(UActorComponent::StaticClass(),TEXT("GetOwner"),X,Y+1,Mesh)->GetReturnValuePin();
    auto* Exists=G.Branch(In,G.Valid(Owner,X+1,Y+1),X+2,Y);
    auto* Hidden=G.Read(Owner,AActor::StaticClass(),TEXT("bHidden"),X+2,Y+2);
    auto* Recent=G.Call(UPrimitiveComponent::StaticClass(),TEXT("WasRecentlyRendered"),X+2,Y+1,Mesh);
    G.Default(Recent,TEXT("Tolerance"),TEXT("0.35"));
    auto* Live=G.Branch(Exists->GetThenPin(),G.Math(TEXT("BooleanAND"),Recent->GetReturnValuePin(),X+4,Y+1,G.Math(TEXT("Not_PreBool"),Hidden,X+3,Y+2)),X+5,Y);
    if(Miss){auto* Either=G.Sequence(Exists->GetElsePin(),X+6,Y+2);G.Link(Live->GetElsePin(),Either->GetExecPin());*Miss=Either->GetThenPinGivenIndex(0);}
    return Live->GetThenPin();
}
void Remember(FPanelGraph& G,PPin In,PPin Mesh,int X,int Y,bool AdditionalPart=false){
    // Only run the full layout checks after a fast match against any family.
    PPin Fast=nullptr;int N=0;
    for(const auto& R:SPSettings().Routes){
        auto* Check=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterialIndex"),X,Y+1+N,Mesh);
        const FString SlotName=R.First!=INDEX_NONE?SPSettings().FirstBinding(R).FirstSlot:R.ReferenceSlotName;
        const int32 SlotIndex=R.First!=INDEX_NONE?SPSettings().FirstBinding(R).Slots[0]:R.ReferenceSlotIndex;
        G.Default(Check,TEXT("MaterialSlotName"),*SlotName);
        auto* Test=G.Math(TEXT("EqualEqual_IntInt"),Check->GetReturnValuePin(),X+1,Y+1+N,nullptr,*FString::FromInt(SlotIndex));
        Fast=Fast?G.Math(TEXT("BooleanOR"),Fast,X+2,Y+1+N,Test):Test;++N;
    }
    auto* Owner=G.Call(UActorComponent::StaticClass(),TEXT("GetOwner"),X-1,Y-3,Mesh)->GetReturnValuePin();
    auto* TestOwner=G.Branch(In,Fast,X+2,Y);
    auto* ValidOwner=G.Branch(TestOwner->GetThenPin(),G.Valid(Owner,X,Y-3),X+1,Y-3);
    auto* Hidden=G.Read(Owner,AActor::StaticClass(),TEXT("bHidden"),X+2,Y-3);
    auto* Candidate=G.Branch(ValidOwner->GetThenPin(),G.Math(TEXT("Not_PreBool"),Hidden,X+3,Y-3),X+4,Y-3);
    auto* Ok=G.Branch(Candidate->GetThenPin(),Eligible(G,Mesh,X+3,Y+1,false),X+8,Y);
    auto* List=G.Get(AdditionalPart?PartTargets:ListName,X+8,Y-1);
    auto* Add=G.Array(TEXT("Array_AddUnique"),List,X+9,Y);
    G.Link(Mesh,Add->FindPinChecked(TEXT("NewItem")));
    if(AdditionalPart){
        auto* Known=G.Array(TEXT("Array_Contains"),List,X+9,Y+1);
        G.Link(Mesh,Known->FindPinChecked(TEXT("ItemToFind")));
        auto* New=G.Branch(Ok->GetThenPin(),Known->GetReturnValuePin(),X+10,Y);
        G.Set(G.Run(New->GetElsePin(),Add),DirtyName,X+11,Y,nullptr,TEXT("true"));
        return;
    }
    auto* Done=G.Run(Ok->GetThenPin(),Add);
    // Collect passive components for materials, but only live drivers can own input.
    if(SPSettings().Routes.ContainsByPredicate([](const auto& Route){return Route.HostClass.IsEmpty();})){
        Done=G.Branch(Done,Eligible(G,Mesh,X+9,Y+3),X+10,Y)->GetThenPin();
    }
    auto* First=G.Branch(Done,G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPPreferred"),X+9,Y-2),X+10,Y-2,nullptr,TEXT("0")),X+11,Y);
    auto* Active=LiveBranch(G,First->GetThenPin(),Mesh,X+12,Y);
    G.Set(Active,TEXT("SPPreferred"),X+18,Y,Add->GetReturnValuePin());
}

// Physics & bone-driven morph discovery must not depend on a switch or an input owner.
bool HasMorphMotion(){
    return SPSettings().Morphs.ContainsByPredicate([](const FSPMorph& M){return !M.Bones.IsEmpty();});
}
bool HasMotion(){return SPSettings().HasDynamics() || HasMorphMotion();}
bool RouteHasMotion(int32 J){
    return (J==SPSettings().Local && SPSettings().HasDynamics()) ||
        SPSettings().Morphs.ContainsByPredicate([&](const FSPMorph& M){return M.Route==J && !M.Bones.IsEmpty();});
}
bool HasPeerWake(){
    return HasMotion() || SPSettings().HasPanel();
}
bool RouteCanWake(int32 J){
    return !SPSettings().Routes[J].HostClass.IsEmpty() &&
        (RouteHasMotion(J) || SPSettings().HasPanel());
}
FName RouteProbeBone(int32 J){
    if(J==SPSettings().Local && SPSettings().HasDynamics())return SPSettings().Dynamics[0].Bones[0];
    for(const auto& M:SPSettings().Morphs)if(M.Route==J && !M.Bones.IsEmpty())return M.Bones[0].Bone;
    return NAME_None;
}
bool HasVisibilitySync(){return SPSettings().HasVisibilityFollowers();}
// A team roster preview may have neither a ticking animation nor a post process.
// Match the actual mesh and both slot names before touching one section.
void SyncPreviewSkin(FPanelGraph& G,PPin In,PPin Mesh,const FSPRoute& R,int X,int Y){
    if(R.VisibilityFollowers.IsEmpty())return;
    auto* Skinned=USkinnedMeshComponent::StaticClass();
    auto* Lods=G.Call(Skinned,TEXT("GetNumLODs"),X,Y,Mesh);
    auto* Seq=G.Sequence(In,X+1,Y);
    int32 Index=0;
    for(const auto& Pair:R.VisibilityFollowers){
        auto AtSlot=[&](int32 I){
            auto* Find=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterialIndex"),X+2,Y+I,Mesh);
            G.Default(Find,TEXT("MaterialSlotName"),*R.SlotNames[I]);
            return G.Math(TEXT("EqualEqual_IntInt"),Find->GetReturnValuePin(),X+3,Y+I,nullptr,*FString::FromInt(I));
        };
        auto* ValidPair=G.Math(TEXT("BooleanAND"),AtSlot(Pair.Value),X+4,Y,AtSlot(Pair.Key));
        for(int32 L=0;L<R.LODs;++L){
            if(Index>=2)Seq->AddInputPin();
            int32 Row=Y+5*Index;
            auto* Exists=G.Math(TEXT("Greater_IntInt"),Lods->GetReturnValuePin(),X+4,Row+2,nullptr,*FString::FromInt(L));
            auto* Gate=G.Branch(Seq->GetThenPinGivenIndex(Index++),G.Math(TEXT("BooleanAND"),ValidPair,X+5,Row,Exists),X+6,Row);
            auto Read=[&](int32 Id,int32 Col){
                auto* Call=G.Call(Skinned,TEXT("IsMaterialSectionShown"),Col,Row,Mesh);
                G.Default(Call,TEXT("MaterialID"),*FString::FromInt(Id));
                G.Default(Call,TEXT("LODIndex"),*FString::FromInt(L));
                return Call;
            };
            auto* Source=Read(Pair.Value,X+7);
            auto* Target=Read(Pair.Key,X+8);
            auto* Compare=G.Run(G.Run(Gate->GetThenPin(),Source),Target);
            auto* Changed=G.Math(TEXT("NotEqual_BoolBool"),Source->GetReturnValuePin(),X+9,Row+1,Target->GetReturnValuePin());
            auto* Apply=G.Branch(Compare,Changed,X+10,Row);
            auto* Write=G.Call(Skinned,TEXT("ShowMaterialSection"),X+11,Row,Mesh);
            G.Default(Write,TEXT("MaterialID"),*FString::FromInt(Pair.Key));
            G.Default(Write,TEXT("SectionIndex"),*FString::FromInt(Pair.Key));
            G.Default(Write,TEXT("LODIndex"),*FString::FromInt(L));
            G.Link(Source->GetReturnValuePin(),Write->FindPinChecked(TEXT("bShow")));
            G.Run(Apply->GetThenPin(),Write);
        }
    }
}
void RememberActorMeshes(FPanelGraph& G,PPin In,PPin Actor,int X,int Y,bool AdditionalPart=false){
    auto* Comps=G.Call(AActor::StaticClass(),TEXT("K2_GetComponentsByClass"),X,Y-1,Actor);
    GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Comps->FindPinChecked(TEXT("ComponentClass")),USkeletalMeshComponent::StaticClass());
    auto* Stored=G.Set(In,TEXT("SPComponents"),X+1,Y,Comps->GetReturnValuePin());
    EachPeer(G,Stored,G.Get(TEXT("SPComponents"),X+1,Y-2),TEXT("SPCompI"),X+2,Y,[&](PPin Step,PPin Item){
        auto* As=G.AsMesh(Step,Item,X+8,Y);
        auto* Start=As->GetValidCastPin();
        if(HasPeerWake() || HasVisibilitySync()){
            auto* Check=G.Invoke(Start,TEXT("SPInspectMotion"),X+9,Y-4);
            G.Link(As->GetCastResultPin(),Check->GetOwningNode()->FindPinChecked(TEXT("BodyComponent")));
            Start=Check;
        }
        if(SPSettings().HasPanel())Remember(G,Start,As->GetCastResultPin(),X+9,Y,AdditionalPart);
    });
}

void RememberAnchor(FPanelGraph& G,PPin In,PPin Target){
    auto* Seq=G.Sequence(In,5,-4);
    Remember(G,Seq->GetThenPinGivenIndex(0),Target,6,-5);
    auto* Owner=G.Call(UActorComponent::StaticClass(),TEXT("GetOwner"),6,-7,Target)->GetReturnValuePin();
    auto* HasOwner=G.Branch(Seq->GetThenPinGivenIndex(1),G.Valid(Owner,7,-7),8,-7);
    auto* Related=G.Sequence(HasOwner->GetThenPin(),9,-7);
    RememberActorMeshes(G,Related->GetThenPinGivenIndex(0),Owner,10,-8);

    // The attachment tree crosses Actor boundaries, including ChildActor roots.
    auto* Root=G.Call(AActor::StaticClass(),TEXT("K2_GetRootComponent"),10,-12,Owner)->GetReturnValuePin();
    auto* HasRoot=G.Branch(Related->GetThenPinGivenIndex(1),G.Valid(Root,11,-12),12,-11);
    auto* Parents=G.Call(USceneComponent::StaticClass(),TEXT("GetParentComponents"),13,-11,Root);
    auto* Store=G.Set(HasRoot->GetThenPin(),AttachParents,14,-11,Parents->FindPinChecked(TEXT("Parents"),EGPD_Output));
    auto* Chain=G.Get(AttachParents,14,-12);
    auto* HasParent=G.Branch(Store,G.Array(TEXT("Array_IsNotEmpty"),Chain,15,-12)->GetReturnValuePin(),16,-11);
    auto VisitTree=[&](PPin Flow,PPin Scene,int Y){
        auto* Children=G.Call(USceneComponent::StaticClass(),TEXT("GetChildrenComponents"),16,Y,Scene);
        G.Default(Children,TEXT("bIncludeAllDescendants"),TEXT("true"));
        auto* Stored=G.Set(Flow,AttachChildren,17,Y,Children->FindPinChecked(TEXT("Children"),EGPD_Output));
        EachPeer(G,Stored,G.Get(AttachChildren,18,Y-1),TEXT("SPCompI"),19,Y,[&](PPin Step,PPin Item){
            auto* As=G.AsMesh(Step,Item,23,Y);
            Remember(G,As->GetValidCastPin(),As->GetCastResultPin(),24,Y);
        });
    };
    VisitTree(HasParent->GetElsePin(),Root,-11);
    auto* Count=G.Array(TEXT("Array_Length"),Chain,15,-16)->GetReturnValuePin();
    auto* Last=G.At(Chain,G.Math(TEXT("Subtract_IntInt"),Count,16,-16,nullptr,TEXT("1")),17,-16);
    auto* ParentValid=G.Branch(HasParent->GetThenPin(),G.Valid(Last,18,-16),19,-15);
    auto* Tree=G.Sequence(ParentValid->GetThenPin(),20,-15);
    auto* RootMesh=G.AsMesh(Tree->GetThenPinGivenIndex(0),Last,21,-18);
    Remember(G,RootMesh->GetValidCastPin(),RootMesh->GetCastResultPin(),22,-18);
    VisitTree(Tree->GetThenPinGivenIndex(1),Last,-15);
}

void DiscoverPeers(FPanelGraph& G,PPin In){
    In=G.Set(In,TEXT("SPPreferred"),0,0,nullptr,TEXT("-1"));
    auto* Reset=G.Run(In,G.Array(TEXT("Array_Clear"),G.Get(ListName,0,-1),1,0));
    auto* Seq=G.Sequence(Reset,2,0);Seq->AddInputPin();Seq->AddInputPin();Seq->AddInputPin();
    auto* Done=Seq->GetThenPinGivenIndex(4);
    for(auto Name:{FName(TEXT("SPComponents")),FName(TEXT("SPAttachments")),AttachParents,AttachChildren}){
        Done=G.Run(Done,G.Array(TEXT("Array_Clear"),G.Get(Name,3,28),4,28));
    }
    auto* Target=G.Get(TargetMesh,2,-3);
    auto* Has=G.Branch(Seq->GetThenPinGivenIndex(0),G.Valid(Target,3,-3),4,-3);
    RememberAnchor(G,Has->GetThenPin(),Target);
    int K=0;
    for(auto* Class:{APawn::StaticClass(),ASkeletalMeshActor::StaticClass()}){
        int Y=6+K*11;
        auto* Find=G.Call(UGameplayStatics::StaticClass(),TEXT("GetAllActorsOfClass"),3,Y);
        GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Find->FindPinChecked(TEXT("ActorClass")),Class);
        auto* Begin=G.Run(Seq->GetThenPinGivenIndex(++K),Find);
        EachPeer(G,Begin,Find->FindPinChecked(TEXT("OutActors")),TEXT("SPActorI"),4,Y,[&](PPin Act,PPin Actor){
            auto* Both=G.Sequence(Act,10,Y);
            RememberActorMeshes(G,Both->GetThenPinGivenIndex(0),Actor,11,Y);
            // Some preview actors own the skeletal component on a nested actor.
            // Evaluate the pure query once, with its own list and traversal index.
            auto* Attached=G.Call(AActor::StaticClass(),TEXT("GetAttachedActors"),10,Y+3,Actor);
            G.Default(Attached,TEXT("bRecursivelyIncludeAttachedActors"),TEXT("true"));
            auto* Hosts=G.Set(Both->GetThenPinGivenIndex(1),TEXT("SPAttachments"),11,Y+5,Attached->FindPinChecked(TEXT("OutActors")));
            EachPeer(G,Hosts,G.Get(TEXT("SPAttachments"),11,Y+4),TEXT("SPHostI"),12,Y+5,[&](PPin Go,PPin Host){
                RememberActorMeshes(G,Go,Host,18,Y+5);
            });
        });
    }
    {
        // A standalone part can also have a second instance in a preview actor.
        EachPeer(G,Seq->GetThenPinGivenIndex(3),G.Get(PartTargets,3,32),TEXT("SPActorI"),4,32,[&](PPin Step,PPin Mesh){
            Remember(G,Step,Mesh,10,32);
        });
    }
}

// Keep the foreground search independent of the background component scan.
// Only the foreground search stops when it finds a mesh that can open the UI.
void SeekStage(FPanelGraph& G,PPin In,bool AdditionalParts){
    const FName ActorsName=AdditionalParts?PartActors:FName(TEXT("SPStageActors"));
    const FName Remaining=AdditionalParts?PartRemaining:FName(TEXT("SPRemaining"));
    auto* Actors=G.Get(ActorsName,0,-1);
    auto* Work=G.Sequence(In,1,0);Work->AddInputPin();
    auto* Fresh=G.Branch(Work->GetThenPinGivenIndex(0),G.Array(TEXT("Array_IsNotEmpty"),Actors,1,2)->GetReturnValuePin(),2,0);
    auto* Find=G.Call(UGameplayStatics::StaticClass(),TEXT("GetAllActorsOfClass"),3,0);
    GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Find->FindPinChecked(TEXT("ActorClass")),AActor::StaticClass());
    auto* Stored=G.Set(G.Run(Fresh->GetElsePin(),Find),ActorsName,4,0,Find->FindPinChecked(TEXT("OutActors")));
    G.Set(Stored,Remaining,5,0,G.Array(TEXT("Array_Length"),Actors,4,1)->GetReturnValuePin());
    auto* Start=G.Set(Work->GetThenPinGivenIndex(1),TEXT("SPBatch"),2,5,nullptr,TEXT("0"));
    auto* Id=G.Get(Remaining,3,6);
    auto* More=G.Math(TEXT("Greater_IntInt"),Id,4,6,nullptr,TEXT("0"));
    auto* Pending=More;
    if(!AdditionalParts){
        auto* Waiting=G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPPreferred"),3,7),4,7,nullptr,TEXT("0"));
        Pending=G.Math(TEXT("BooleanAND"),More,5,6,Waiting);
    }
    auto* Budget=G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPBatch"),4,8),5,8,nullptr,TEXT("384"));
    auto* Test=G.Branch(Start,G.Math(TEXT("BooleanAND"),Pending,6,6,Budget),7,5);
    auto* Prev=G.Set(Test->GetThenPin(),Remaining,8,5,G.Math(TEXT("Subtract_IntInt"),Id,7,7,nullptr,TEXT("1")));
    auto* Step=G.Sequence(Prev,9,5);
    G.Link(Inc(G,Step->GetThenPinGivenIndex(1),TEXT("SPBatch"),10,9),Test->GetExecPin());
    auto* Actor=G.At(Actors,Id,9,6);
    auto* Valid=G.Branch(Step->GetThenPinGivenIndex(0),G.Valid(Actor,10,6),11,5);
    RememberActorMeshes(G,Valid->GetThenPin(),Actor,14,5,AdditionalParts);
    auto* End=G.Run(Work->GetThenPinGivenIndex(2),G.Array(TEXT("Array_Clear"),G.Get(TEXT("SPComponents"),2,12),3,11));
    auto* Finished=G.Branch(End,Pending,5,11);
    G.Run(Finished->GetElsePin(),G.Array(TEXT("Array_Clear"),Actors,6,12));
}

// A pooled preview can be disabled again even with the same component path.
static const FName RecentMotion(TEXT("SPMotionPaths"));
static const FName PriorMotion(TEXT("SPPreviousMotion"));
static const FName RotateAt(TEXT("SPRotateMotion"));
static const FName ExpireAt(TEXT("SPExpireMotion"));
PPin MotionKey(FPanelGraph& G,PPin Mesh,int X,int Y){
    auto* Key=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("GetPathName"),X,Y);
    G.Link(Mesh,Key->FindPinChecked(TEXT("Object")));return Key->GetReturnValuePin();
}
// Promote VisibilityBasedAnimTickOption to AlwaysTickPoseAndRefreshBones only when
// required: CharShow SceneCapture (no LastRenderTime), throttled budgeted AnimBP
// components (!IsComponentTickEnabled && HasBPAnim), or restricted montage/render-only
// tick policies (> AlwaysTickPose). Normal gameplay pawns on AlwaysTickPose stay untouched.
PPin PromoteAnimTick(FPanelGraph& G,PPin In,PPin Mesh,PPin TickEnabledPin,PPin HasBPAnimPin,int X,int Y){
    auto* Dispatch=G.Sequence(In,X,Y);
    auto* Owner=G.Call(UActorComponent::StaticClass(),TEXT("GetOwner"),X-4,Y-2,Mesh)->GetReturnValuePin();
    auto* Class=G.Call(UGameplayStatics::StaticClass(),TEXT("GetObjectClass"),X-3,Y-2);
    G.Link(Owner,Class->FindPinChecked(TEXT("Object")));
    auto* SoftClass=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_ClassToSoftClassReference"),X-2,Y-3);
    G.Link(Class->GetReturnValuePin(),SoftClass->FindPinChecked(TEXT("Class")));
    auto* Name=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassReferenceToString"),X-2,Y-2);
    G.Link(SoftClass->GetReturnValuePin(),Name->FindPinChecked(TEXT("SoftClassReference")));
    auto* Showcase=G.Call(UKismetStringLibrary::StaticClass(),TEXT("StartsWith"),X-1,Y-2);
    G.Link(Name->GetReturnValuePin(),Showcase->FindPinChecked(TEXT("SourceString")));
    G.Default(Showcase,TEXT("InPrefix"),TEXT("/Game/ArtRes/LevelSequenceRes/CharShow/BP_CharShow/"));
    auto* Budgeted=G.Math(TEXT("BooleanAND"),G.Math(TEXT("Not_PreBool"),TickEnabledPin,X-2,Y-4),X-1,Y-4,HasBPAnimPin);
    auto* CurOpt=G.Read(Mesh,USkinnedMeshComponent::StaticClass(),TEXT("VisibilityBasedAnimTickOption"),X-2,Y-5);
    auto* Restricted=G.Math(TEXT("Greater_ByteByte"),CurOpt,X-1,Y-5,nullptr,TEXT("1"));
    auto* ShouldPromote=G.Math(TEXT("BooleanOR"),G.Math(TEXT("BooleanOR"),Showcase->GetReturnValuePin(),X,Y-3,Budgeted),X,Y-4,Restricted);
    auto* OnlyNeeded=G.Branch(Dispatch->GetThenPinGivenIndex(0),ShouldPromote,X+1,Y-2);
    G.WriteMember(OnlyNeeded->GetThenPin(),Mesh,USkinnedMeshComponent::StaticClass(),TEXT("VisibilityBasedAnimTickOption"),X+2,Y-2,TEXT("AlwaysTickPoseAndRefreshBones"));
    return Dispatch->GetThenPinGivenIndex(1);
}
void MotionPreview(FPanelGraph& G,PPin In,PPin Mesh,PPin ClassOK,bool bForceAnimTick){
    auto* SK=USkeletalMeshComponent::StaticClass();
    auto* Tick=G.Call(UActorComponent::StaticClass(),TEXT("IsComponentTickEnabled"),42,91,Mesh);
    if(Tick->GetExecPin())In=G.Run(In,Tick);
    auto* MainAnim=G.Call(SK,TEXT("GetAnimInstance"),42,89,Mesh);
    if(MainAnim->GetExecPin())In=G.Run(In,MainAnim);
    auto* AnimMode=G.Call(SK,TEXT("GetAnimationMode"),42,90,Mesh);
    auto* IsAnimBP=G.Math(TEXT("EqualEqual_ByteByte"),AnimMode->GetReturnValuePin(),43,90,nullptr,TEXT("0"));
    auto* HasBPAnim=G.Math(TEXT("BooleanAND"),G.Valid(MainAnim->GetReturnValuePin(),43,89),44,89,IsAnimBP);
    auto* TickOrAnim=G.Math(TEXT("BooleanOR"),Tick->GetReturnValuePin(),44,91,HasBPAnim);
    auto* Disabled=G.Call(SK,TEXT("GetDisablePostProcessBlueprint"),42,92,Mesh);
    if(Disabled->GetExecPin())In=G.Run(In,Disabled);
    auto* Post0=G.Call(SK,TEXT("GetPostProcessInstance"),42,96,Mesh);
    if(Post0->GetExecPin())In=G.Run(In,Post0);
    auto* Paused=G.Read(Mesh,SK,TEXT("bPauseAnims"),42,93);
    auto* NoUpdate=G.Read(Mesh,SK,TEXT("bNoSkeletonUpdate"),42,94);
    auto* Follow=G.Valid(G.Read(Mesh,USkinnedMeshComponent::StaticClass(),TEXT("LeaderPoseComponent"),42,95),43,95);
    auto* Off=Disabled->GetReturnValuePin();
    auto* NoPP=G.Math(TEXT("Not_PreBool"),G.Valid(Post0->GetReturnValuePin(),43,96),44,96);
    auto* NeedsWake=G.Math(TEXT("BooleanOR"),Off,45,92,NoPP);
    auto* Path=MotionKey(G,Mesh,42,98);
    auto* Attempts=G.Get(TEXT("SPMotionPaths"),42,99);
    auto* Seen=G.Array(TEXT("Array_Contains"),Attempts,44,99);
    G.Link(Path,Seen->FindPinChecked(TEXT("ItemToFind")));
    // Never tick or reparent a follower. A native setter can re-initialize an existing instance.
    auto* BaseOk=G.Branch(In,ClassOK,45,87)->GetThenPin();
    BaseOk=G.Branch(BaseOk,TickOrAnim,46,87)->GetThenPin();
    BaseOk=G.Branch(BaseOk,Paused,47,87)->GetElsePin();
    BaseOk=G.Branch(BaseOk,NoUpdate,48,87)->GetElsePin();
    BaseOk=G.Branch(BaseOk,Follow,49,87)->GetElsePin();
    if(bForceAnimTick){
        BaseOk=PromoteAnimTick(G,BaseOk,Mesh,Tick->GetReturnValuePin(),HasBPAnim,50,80);
    }
    auto* Try=G.Branch(BaseOk,NeedsWake,50,87)->GetThenPin();
    Try=G.Branch(Try,Seen->GetReturnValuePin(),51,87)->GetElsePin();
    auto* Prior=G.Array(TEXT("Array_Contains"),G.Get(PriorMotion,43,101),44,101);
    G.Link(Path,Prior->FindPinChecked(TEXT("ItemToFind")));
    Try=G.Branch(Try,Prior->GetReturnValuePin(),52,87)->GetElsePin();
    auto* Len=G.Array(TEXT("Array_Length"),Attempts,52,89);
    Try=G.Branch(Try,G.Math(TEXT("Less_IntInt"),Len->GetReturnValuePin(),52,88,nullptr,TEXT("64")),53,87)->GetThenPin();
    auto* Add=G.Array(TEXT("Array_AddUnique"),Attempts,54,87);
    G.Link(Path,Add->FindPinChecked(TEXT("NewItem")));
    auto* Wake=G.Run(Try,Add);
    auto* NeedInit=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("SetBoolPropertyByName"),55,85);
    G.Link(Mesh,NeedInit->FindPinChecked(TEXT("Object")));
    G.Default(NeedInit,TEXT("PropertyName"),TEXT("bNeedInitPostProcessAnimInstance"));
    G.Default(NeedInit,TEXT("Value"),TEXT("true"));
    Wake=G.Run(Wake,NeedInit);
    auto* Enable=G.Call(SK,TEXT("SetDisablePostProcessBlueprint"),56,87,Mesh);
    G.Default(Enable,TEXT("bInDisablePostProcess"),TEXT("false"));
    Wake=G.Run(Wake,Enable);
    auto* CurPP=G.Call(SK,TEXT("GetPostProcessInstance"),57,89,Mesh);
    if(CurPP->GetExecPin())Wake=G.Run(Wake,CurPP);
    auto* StillNull=G.Math(TEXT("Not_PreBool"),G.Valid(CurPP->GetReturnValuePin(),58,89),59,89);
    auto* NeedSpawn=G.Math(TEXT("BooleanAND"),StillNull,59,87,IsAnimBP);
    auto* SpawnBranch=G.Branch(Wake,NeedSpawn,60,87);
    auto* Reinit=G.Call(SK,TEXT("SetAnimationMode"),61,87,Mesh);
    G.Default(Reinit,TEXT("InAnimationMode"),TEXT("AnimationBlueprint"));
    G.Default(Reinit,TEXT("bForceInitAnimScriptInstance"),TEXT("true"));
    G.Run(SpawnBranch->GetThenPin(),Reinit);
}

// Two short windows avoid reinitializing every frame. Strings only, never an
// actor/instance reference. Evict even when the input controller is asleep.
PPin MotionTick(FPanelGraph& G,PPin In){
    auto* Work=G.Sequence(In,-29,-5);
    auto* Now=G.Call(UGameplayStatics::StaticClass(),TEXT("GetRealTimeSeconds"),-28,-9)->GetReturnValuePin();
    auto* Due=G.Branch(Work->GetThenPinGivenIndex(0),G.Math(TEXT("GreaterEqual_DoubleDouble"),Now,-27,-8,G.Get(RotateAt,-28,-7)),-26,-5);
    auto* Copy=G.Set(Due->GetThenPin(),PriorMotion,-25,-5,G.Get(RecentMotion,-26,-4));
    auto* Clear=G.Run(Copy,G.Array(TEXT("Array_Clear"),G.Get(RecentMotion,-24,-4),-24,-5));
    G.Set(Clear,RotateAt,-23,-5,G.Math(TEXT("Add_DoubleDouble"),Now,-24,-7,nullptr,TEXT("0.42")));
    return Work->GetThenPinGivenIndex(1);
}
PPin ClearMotion(FPanelGraph& G,PPin In){
    for(auto Field:{RecentMotion,PriorMotion})In=G.Run(In,G.Array(TEXT("Array_Clear"),G.Get(Field,23,-10),24,-10));
    return G.Set(In,RotateAt,25,-10,nullptr,TEXT("0"));
}
void InstallMotion(UWidgetBlueprint* BP){
    const bool Silent=!SPSettings().HasPanel();
    FEdGraphPinType Type;
    auto Add=[&](FName Name){
        bool Added=FBlueprintEditorUtils::AddMemberVariable(BP,Name,Type);check(Added);
        BP->NewVariables[FBlueprintEditorUtils::FindNewVariableIndex(BP,Name)].PropertyFlags|=CPF_Transient;
    };
    Type.PinCategory=UEdGraphSchema_K2::PC_String;Type.ContainerType=EPinContainerType::Array;
    Add(RecentMotion);Add(PriorMotion);
    Type=FEdGraphPinType();Type.PinCategory=UEdGraphSchema_K2::PC_Real;Type.PinSubCategory=UEdGraphSchema_K2::PC_Double;
    Add(RotateAt);
    if(Silent){
        Add(NextPartScan);Add(ExpireAt);
        Type=FEdGraphPinType();Type.PinCategory=UEdGraphSchema_K2::PC_Int;
        Add(PartRemaining);Add(TEXT("SPBatch"));Add(TEXT("SPCompI"));
        Type.PinCategory=UEdGraphSchema_K2::PC_Object;Type.ContainerType=EPinContainerType::Array;
        Type.PinSubCategoryObject=AActor::StaticClass();Add(PartActors);
        Type.PinSubCategoryObject=UActorComponent::StaticClass();Add(TEXT("SPComponents"));
    }
    auto* Fn=SPFunction(BP,TEXT("SPInspectMotion"));
    Type=FEdGraphPinType();Type.PinCategory=UEdGraphSchema_K2::PC_Object;
    Type.PinSubCategoryObject=USkeletalMeshComponent::StaticClass();
    auto* Mesh=Fn->CreateUserDefinedPin(TEXT("BodyComponent"),Type,EGPD_Output);
    FPanelGraph G(Fn->GetGraph());
    auto* Start=Fn->FindPinChecked(UEdGraphSchema_K2::PN_Then);
    auto* SK=USkeletalMeshComponent::StaticClass();
    auto* In=G.Branch(Start,G.Call(USceneComponent::StaticClass(),TEXT("IsVisible"),2,2,Mesh)->GetReturnValuePin(),3,0)->GetThenPin();
    auto* Owner=G.Call(UActorComponent::StaticClass(),TEXT("GetOwner"),2,3,Mesh)->GetReturnValuePin();
    In=G.Branch(In,G.Valid(Owner,3,3),4,0)->GetThenPin();
    In=G.Branch(In,G.Read(Owner,AActor::StaticClass(),TEXT("bHidden"),4,3),5,0)->GetElsePin();
    if(HasVisibilitySync()){
        auto* Checks=G.Sequence(In,6,-27);int32 Idx=0;
        for(const auto& Route:SPSettings().Routes){
            if(Route.VisibilityFollowers.IsEmpty())continue;
            if(Idx>=2)Checks->AddInputPin();
            const int32 Row=-40-Idx*40;
            auto* Hit=G.Branch(Checks->GetThenPinGivenIndex(Idx++),MatchesRoute(G,Mesh,Route,8,Row),12,Row);
            auto* Sync=Hit->GetThenPin();
            if(Silent){
                auto* Now=G.Call(UGameplayStatics::StaticClass(),TEXT("GetRealTimeSeconds"),13,Row+1)->GetReturnValuePin();
                Sync=G.Set(Sync,ExpireAt,15,Row,G.Math(TEXT("Add_DoubleDouble"),Now,14,Row+1,nullptr,TEXT("20.0")));
            }
            SyncPreviewSkin(G,Sync,Mesh,Route,16,Row);
        }
        if(!HasPeerWake()){
            FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
            return;
        }
        if(Idx>=2)Checks->AddInputPin();
        In=Checks->GetThenPinGivenIndex(Idx);
    }
    TArray<int32> MotionRoutes;
    for(int32 J=0;J<SPSettings().Routes.Num();++J){
        if(RouteCanWake(J))MotionRoutes.Add(J);
    }
    if(!MotionRoutes.IsEmpty()){
        auto* RouteSeq=G.Sequence(In,6,0);
        for(int32 Idx=0;Idx<MotionRoutes.Num();++Idx){
            if(Idx>=2)RouteSeq->AddInputPin();
            const int32 J=MotionRoutes[Idx];
            const auto& R=SPSettings().Routes[J];
            const int32 Row=Idx*55;
            PPin RFlow=RouteSeq->GetThenPinGivenIndex(Idx);
            RFlow=G.Branch(RFlow,MatchesRoute(G,Mesh,R,8,Row),12,Row)->GetThenPin();
            const FName ProbeBone=RouteProbeBone(J);
            if(!ProbeBone.IsNone()){
                auto* Bone=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("GetBoneIndex"),13,Row+2,Mesh);
                G.Default(Bone,TEXT("BoneName"),*ProbeBone.ToString());
                if(Bone->GetExecPin())RFlow=G.Run(RFlow,Bone);
                auto* HasBone=G.Math(TEXT("GreaterEqual_IntInt"),Bone->GetReturnValuePin(),14,Row+2,nullptr,TEXT("0"));
                RFlow=G.Branch(RFlow,HasBone,15,Row)->GetThenPin();
            }
            auto* Post=G.Call(SK,TEXT("GetPostProcessInstance"),16,Row+1,Mesh);
            if(Post->GetExecPin())RFlow=G.Run(RFlow,Post);
            auto* Anim=Post->GetReturnValuePin();
            auto* HasAnim=G.Valid(Anim,17,Row+1);
            auto* Class=G.Call(UGameplayStatics::StaticClass(),TEXT("GetObjectClass"),18,Row+2);
            G.Link(Anim,Class->FindPinChecked(TEXT("Object")));
            auto* Path=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("MakeSoftClassPath"),17,Row+5);
            G.Default(Path,TEXT("PathString"),*R.HostClass);
            auto* Soft=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassPathToSoftClassRef"),18,Row+5);
            G.Link(Path->GetReturnValuePin(),Soft->FindPinChecked(TEXT("SoftClassPath")));
            auto* Resolve=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassReferenceToClass"),19,Row+5);
            G.Link(Soft->GetReturnValuePin(),Resolve->FindPinChecked(TEXT("SoftClass")));
            auto* Match=G.Call(UKismetMathLibrary::StaticClass(),TEXT("EqualEqual_ClassClass"),20,Row+3);
            G.Link(Class->GetReturnValuePin(),Match->FindPinChecked(TEXT("A")));
            G.Link(Resolve->GetReturnValuePin(),Match->FindPinChecked(TEXT("B")));
            auto* AnimIsHost=G.Math(TEXT("BooleanAND"),HasAnim,21,Row+2,Match->GetReturnValuePin());
            auto* NullUninit=G.Math(TEXT("Not_PreBool"),HasAnim,19,Row+7);
            auto* ClassOK=G.Math(TEXT("BooleanOR"),AnimIsHost,22,Row+3,NullUninit);
            RFlow=G.Branch(RFlow,ClassOK,23,Row)->GetThenPin();
            if(Silent){
                auto* Now=G.Call(UGameplayStatics::StaticClass(),TEXT("GetRealTimeSeconds"),24,Row+3)->GetReturnValuePin();
                RFlow=G.Set(RFlow,ExpireAt,25,Row,G.Math(TEXT("Add_DoubleDouble"),Now,25,Row+2,nullptr,TEXT("20.0")));
            }
            MotionPreview(G,RFlow,Mesh,ClassOK,RouteHasMotion(J));
        }
    }
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}

void SilentMotionWidget(UWidgetBlueprint* BP){
    InstallMotion(BP);
    auto* Scan=SPFunction(BP,TEXT("SPFindMotion"));
    FPanelGraph Lookup(Scan->GetGraph());
    SeekStage(Lookup,Scan->FindPinChecked(UEdGraphSchema_K2::PN_Then),true);
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
    FPanelGraph G(FBlueprintEditorUtils::FindEventGraph(BP));
    auto* Now=G.Call(UGameplayStatics::StaticClass(),TEXT("GetRealTimeSeconds"),-6,9)->GetReturnValuePin();
    auto* Init=SetPanelVisibility(G,G.Event(TEXT("Construct"),-3),nullptr,TEXT("HitTestInvisible"),-10,-3);
    G.Set(Init,ExpireAt,-7,-3,G.Math(TEXT("Add_DoubleDouble"),Now,-8,-2,nullptr,TEXT("20.0")));
    auto* Tick=MotionTick(G,G.Event(TEXT("Tick"),0));
    auto* Pending=G.Array(TEXT("Array_IsNotEmpty"),G.Get(PartActors,-6,3),-5,3);
    auto* Still=G.Branch(Tick,Pending->GetReturnValuePin(),-4,0);
    auto* ScanMore=G.Invoke(Still->GetThenPin(),TEXT("SPFindMotion"),2,0);
    auto* Expired=G.Branch(Still->GetElsePin(),G.Math(TEXT("Greater_DoubleDouble"),Now,-4,7,G.Get(ExpireAt,-5,8)),-3,5);
    G.Run(Expired->GetThenPin(),G.Call(UWidget::StaticClass(),TEXT("RemoveFromParent"),-2,4));
    auto* Due=G.Branch(Expired->GetElsePin(),G.Math(TEXT("GreaterEqual_DoubleDouble"),Now,-2,8,G.Get(NextPartScan,-3,9)),-1,6);
    auto* Delayed=G.Set(Due->GetThenPin(),NextPartScan,0,6,G.Math(TEXT("Add_DoubleDouble"),Now,0,8,nullptr,TEXT("0.55")));
    G.Link(Delayed,ScanMore->GetOwningNode()->FindPinChecked(UEdGraphSchema_K2::PN_Execute));
    auto* End=ClearMotion(G,G.Event(TEXT("Destruct"),-10));
    for(auto Name:{PartActors,FName(TEXT("SPComponents"))})End=G.Run(End,G.Array(TEXT("Array_Clear"),G.Get(Name,26,-9),27,-10));
    G.Set(End,NextPartScan,28,-10,nullptr,TEXT("0"));
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}

void ApplyPeers(FPanelGraph& G,PPin In){
    int X=1;for(auto Key:{BodyCount,AltCount,ShownCount,ChangedCount,CopyCount})In=G.Set(In,Key,X++,0,nullptr,TEXT("0"));
    In=G.Set(In,TEXT("SPLevels"),5,-1,nullptr,TEXT(""));
    auto* All=G.Sequence(In,6,0);
    auto* ShowStats=G.Call(UWidget::StaticClass(),TEXT("IsVisible"),7,-14,G.Get(Panel,6,-14))->GetReturnValuePin();
    EachPeer(G,All->GetThenPinGivenIndex(0),G.Get(ListName,6,-1),TEXT("SPPeerI"),7,0,[&](PPin InPeer,PPin Mesh){
        auto* Dispatch=G.Sequence(InPeer,12,0);int RI=0;
        for(const auto& R:SPSettings().Routes){
        if(RI>=2)Dispatch->AddInputPin();const int J=RI++;
        auto* Ok=G.Branch(Dispatch->GetThenPinGivenIndex(J),MatchesRoute(G,Mesh,R,13,-6),18,0);
        auto* Apply=G.Sequence(Ok->GetThenPin(),19,0);int Index=0;
        auto Next=[&](){if(Index>=2)Apply->AddInputPin();return Apply->GetThenPinGivenIndex(Index++);};
        if(!R.VisibilityFollowers.IsEmpty())SyncPreviewSkin(G,Next(),Mesh,R,34,-43);
        // Apply color to the original slots first. Extra parts inherit their
        // own component's material via the established mirror logic below.
        for(const auto& C:SPSettings().Bindings)if(C.Route==J && C.Palette())for(int Slot:C.Slots){
            const int Y=Index*6;Palette::Apply(G,Next(),Mesh,C,Slot,Y);
        }
        for(auto Pair:R.Mirrors){
            int Y=Index*4;
            auto Read=[&](int Id,int DX){auto* M=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterial"),DX,Y+1,Mesh);
                G.Default(M,TEXT("ElementIndex"),*FString::FromInt(Id));return M->GetReturnValuePin();};
            auto* Local=Read(Pair.Value,20);auto* Copy=Read(Pair.Key,21);
            auto* Diff=G.Math(TEXT("NotEqual_ObjectObject"),Local,22,Y+1,Copy);
            auto* Needs=G.Branch(Next(),G.Math(TEXT("BooleanAND"),Diff,23,Y+1,G.Valid(Local,22,Y+2)),24,Y);
            auto* Set=G.Call(UPrimitiveComponent::StaticClass(),TEXT("SetMaterial"),25,Y,Mesh);
            G.Default(Set,TEXT("ElementIndex"),*FString::FromInt(Pair.Key));G.Link(Local,Set->FindPinChecked(TEXT("Material")));G.Run(Needs->GetThenPin(),Set);
        }
        // Only the generated post-process instance for this exact route may
        // receive cached state. Preview components without one still work.
        if(!R.HostClass.IsEmpty()){
            auto* Begin=Next();
            auto* Path=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("MakeSoftClassPath"),21,-24);
            G.Default(Path,TEXT("PathString"),*R.HostClass);
            auto* Soft=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassPathToSoftClassRef"),22,-24);
            G.Link(Path->GetReturnValuePin(),Soft->FindPinChecked(TEXT("SoftClassPath")));
            auto* Resolve=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassReferenceToClass"),23,-24);
            G.Link(Soft->GetReturnValuePin(),Resolve->FindPinChecked(TEXT("SoftClass")));
            const bool RouteHasMorphs=SPSettings().Morphs.ContainsByPredicate([&](const FSPMorph& M){return M.Route==J;});
            if(RouteCanWake(J)){
                auto* Work=G.Sequence(Begin,21,-20);
                PPin WakeFlow=Work->GetThenPinGivenIndex(0);
                auto* Host0=G.Call(USkeletalMeshComponent::StaticClass(),TEXT("GetPostProcessInstance"),20,76,Mesh);
                if(Host0->GetExecPin())WakeFlow=G.Run(WakeFlow,Host0);
                auto* Anim0=Host0->GetReturnValuePin();
                auto* Valid0=G.Valid(Anim0,21,76);
                auto* Class0=G.Call(UGameplayStatics::StaticClass(),TEXT("GetObjectClass"),22,77);
                G.Link(Anim0,Class0->FindPinChecked(TEXT("Object")));
                auto* Equal0=G.Call(UKismetMathLibrary::StaticClass(),TEXT("EqualEqual_ClassClass"),23,77);
                G.Link(Class0->GetReturnValuePin(),Equal0->FindPinChecked(TEXT("A")));
                G.Link(Resolve->GetReturnValuePin(),Equal0->FindPinChecked(TEXT("B")));
                auto* AnimIsHost=G.Math(TEXT("BooleanAND"),Valid0,24,76,Equal0->GetReturnValuePin());
                PPin NullUninit=G.Math(TEXT("Not_PreBool"),Valid0,22,80);
                const FName ProbeBone=RouteProbeBone(J);
                if(!ProbeBone.IsNone()){
                    auto* Bone=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("GetBoneIndex"),21,83,Mesh);
                    G.Default(Bone,TEXT("BoneName"),*ProbeBone.ToString());
                    if(Bone->GetExecPin())WakeFlow=G.Run(WakeFlow,Bone);
                    auto* HasBone=G.Math(TEXT("GreaterEqual_IntInt"),Bone->GetReturnValuePin(),22,83,nullptr,TEXT("0"));
                    NullUninit=G.Math(TEXT("BooleanAND"),NullUninit,24,82,HasBone);
                }
                auto* ClassOK=G.Math(TEXT("BooleanOR"),AnimIsHost,25,79,NullUninit);
                MotionPreview(G,WakeFlow,Mesh,ClassOK,RouteHasMotion(J));
                Begin=Work->GetThenPinGivenIndex(1);
            }
            // Re-fetch after wake so a newly re-enabled host receives properties immediately.
            auto* Host=G.Call(USkeletalMeshComponent::StaticClass(),TEXT("GetPostProcessInstance"),20,-20,Mesh);
            auto* Anim=Host->GetReturnValuePin();
            if(Host->GetExecPin())Begin=G.Run(Begin,Host);
            auto* Valid=G.Branch(Begin,G.Valid(Anim,21,-21),22,-20);
            auto* Class=G.Call(UGameplayStatics::StaticClass(),TEXT("GetObjectClass"),22,-22);
            G.Link(Anim,Class->FindPinChecked(TEXT("Object")));
            auto* Equal=G.Call(UKismetMathLibrary::StaticClass(),TEXT("EqualEqual_ClassClass"),24,-22);
            G.Link(Class->GetReturnValuePin(),Equal->FindPinChecked(TEXT("A")));
            G.Link(Resolve->GetReturnValuePin(),Equal->FindPinChecked(TEXT("B")));
            auto* Flow=G.Branch(Valid->GetThenPin(),Equal->GetReturnValuePin(),25,-20)->GetThenPin();
            int PushX=26;
            for(const auto& Rule:R.Visibility){
                auto* Push=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("SetBoolPropertyByName"),PushX,-20);
                G.Link(Anim,Push->FindPinChecked(TEXT("Object")));
                G.Default(Push,TEXT("PropertyName"),*SPMask(Rule.Key).ToString());
                G.Link(HiddenBy(G,Rule.Value,PushX,-19),Push->FindPinChecked(TEXT("Value")));
                Flow=G.Run(Flow,Push);PushX+=2;
            }
            for(const auto& State:R.MorphControlStates){
                auto* Push=G.Call(UKismetSystemLibrary::StaticClass(),State.Value?TEXT("SetIntPropertyByName"):TEXT("SetBoolPropertyByName"),PushX,-20);
                G.Link(Anim,Push->FindPinChecked(TEXT("Object")));
                G.Default(Push,TEXT("PropertyName"),*State.Key.ToString());
                G.Link(G.Get(State.Key,PushX,-19),Push->FindPinChecked(TEXT("Value")));
                Flow=G.Run(Flow,Push);PushX+=2;
            }
            if(RouteHasMorphs){
                for(const auto& Morph:SPSettings().MorphControls){
                    if(Morph.Mode==TEXT("MANUAL") || Morph.Mode==TEXT("ANIMATED")){
                        auto* Value=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("SetDoublePropertyByName"),PushX,-20);
                        G.Link(Anim,Value->FindPinChecked(TEXT("Object")));
                        G.Default(Value,TEXT("PropertyName"),*Morph.ValueState.ToString());
                        G.Link(G.Get(Morph.ValueState,PushX,-19),Value->FindPinChecked(TEXT("Value")));
                        Flow=G.Run(Flow,Value);PushX+=2;
                    }
                    if(Morph.Mode==TEXT("ANIMATED")){
                        auto* Dir=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("SetDoublePropertyByName"),PushX,-20);
                        G.Link(Anim,Dir->FindPinChecked(TEXT("Object")));
                        G.Default(Dir,TEXT("PropertyName"),*Morph.DirectionState.ToString());
                        G.Link(G.Get(Morph.DirectionState,PushX,-19),Dir->FindPinChecked(TEXT("Value")));
                        Flow=G.Run(Flow,Dir);PushX+=2;
                    }
                    auto* Speed=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("SetDoublePropertyByName"),PushX,-20);
                    G.Link(Anim,Speed->FindPinChecked(TEXT("Object")));
                    G.Default(Speed,TEXT("PropertyName"),*Morph.SpeedState.ToString());
                    G.Link(G.Get(Morph.SpeedState,PushX,-19),Speed->FindPinChecked(TEXT("Value")));
                    Flow=G.Run(Flow,Speed);PushX+=2;
                    auto* Playing=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("SetBoolPropertyByName"),PushX,-20);
                    G.Link(Anim,Playing->FindPinChecked(TEXT("Object")));
                    G.Default(Playing,TEXT("PropertyName"),*Morph.PlayingState.ToString());
                    G.Link(G.Get(Morph.PlayingState,PushX,-19),Playing->FindPinChecked(TEXT("Value")));
                    Flow=G.Run(Flow,Playing);PushX+=2;
                }
            }
            auto* Acknowledge=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("SetBoolPropertyByName"),PushX,-20);
            G.Link(Anim,Acknowledge->FindPinChecked(TEXT("Object")));
            G.Default(Acknowledge,TEXT("PropertyName"),TEXT("bSPPeerAccepted"));
            G.Default(Acknowledge,TEXT("Value"),TEXT("true"));
            G.Run(Flow,Acknowledge);
        }
        // Panel-open diagnostics run after WakeMotion so SPLevels reflects live post-wake host status.
        auto* Stats=G.Branch(Next(),ShowStats,19,-10);
        auto* Counters=G.Sequence(Stats->GetThenPin(),19,-9);
        auto* Base=G.Branch(Counters->GetThenPinGivenIndex(0),SameAsset(G,AssetPath(G,Mesh,20,-4),R.Peers[0],22,-4),23,-4);
        Inc(G,Base->GetThenPin(),BodyCount,25,-5);
        PPin Alt=nullptr;
        for(int I=1;I<R.Peers.Num();++I){
            auto* Here=SameAsset(G,AssetPath(G,Mesh,17,-13-I),R.Peers[I],19,-13-I);
            Alt=Alt?G.Math(TEXT("BooleanOR"),Alt,20,-13-I,Here):Here;
        }
        if(Alt){auto* Kind=G.Branch(Base->GetElsePin(),Alt,24,-3);Inc(G,Kind->GetThenPin(),AltCount,25,-3);Inc(G,Kind->GetElsePin(),CopyCount,25,-2);}
        else Inc(G,Base->GetElsePin(),CopyCount,25,-3);
        // One short entry per matched component. Predicted LOD can differ from a view's actual draw.
        auto* Limit=G.Branch(Counters->GetThenPinGivenIndex(1),G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPPeerI"),20,-10),21,-10,nullptr,TEXT("8")),22,-9);
        PPin TagFlow=Limit->GetThenPin();
        auto* Tag=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),22,-8);
        G.Default(Tag,TEXT("A"),TEXT("   B"));
        if(Alt){auto* S=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),21,-7);
            G.Default(S,TEXT("A"),TEXT("   S"));G.Default(S,TEXT("B"),TEXT("   C"));G.Link(Alt,S->FindPinChecked(TEXT("bPickA")));G.Link(S->GetReturnValuePin(),Tag->FindPinChecked(TEXT("B")));}
        else G.Default(Tag,TEXT("B"),TEXT("   C"));
        G.Link(SameAsset(G,AssetPath(G,Mesh,18,-8),R.Peers[0],21,-8),Tag->FindPinChecked(TEXT("bPickA")));
        auto* Level=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("GetPredictedLODLevel"),22,-11,Mesh);
        auto* Number=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Conv_IntToString"),23,-11);
        G.Link(Level->GetReturnValuePin(),Number->FindPinChecked(TEXT("InInt")));
        auto* Recent=G.Call(UPrimitiveComponent::StaticClass(),TEXT("WasRecentlyRendered"),23,-12,Mesh);
        G.Default(Recent,TEXT("Tolerance"),TEXT("0.35"));
        auto* Star=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),24,-12);
        G.Default(Star,TEXT("A"),TEXT("*"));G.Default(Star,TEXT("B"),TEXT(""));G.Link(Recent->GetReturnValuePin(),Star->FindPinChecked(TEXT("bPickA")));
        auto* SKStat=USkeletalMeshComponent::StaticClass();
        auto* StatDis=G.Call(SKStat,TEXT("GetDisablePostProcessBlueprint"),22,-15,Mesh);
        if(StatDis->GetExecPin())TagFlow=G.Run(TagFlow,StatDis);
        auto* StatPost=G.Call(SKStat,TEXT("GetPostProcessInstance"),22,-16,Mesh);
        if(StatPost->GetExecPin())TagFlow=G.Run(TagFlow,StatPost);
        auto* StatAnim=StatPost->GetReturnValuePin();
        auto* StatValid=G.Valid(StatAnim,23,-16);
        auto* StatPaused=G.Read(Mesh,SKStat,TEXT("bPauseAnims"),22,-17);
        auto* StatNoUpd=G.Read(Mesh,SKStat,TEXT("bNoSkeletonUpdate"),22,-18);
        auto* StatFollow=G.Valid(G.Read(Mesh,USkinnedMeshComponent::StaticClass(),TEXT("LeaderPoseComponent"),22,-19),23,-19);
        auto* IsPse=G.Math(TEXT("BooleanOR"),G.Math(TEXT("BooleanOR"),StatPaused,24,-17,StatNoUpd),25,-17,StatFollow);
        PPin CodePin=nullptr;
        if(!R.HostClass.IsEmpty()){
            auto* StatCls=G.Call(UGameplayStatics::StaticClass(),TEXT("GetObjectClass"),23,-14);
            G.Link(StatAnim,StatCls->FindPinChecked(TEXT("Object")));
            auto* StatPath=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("MakeSoftClassPath"),22,-13);
            G.Default(StatPath,TEXT("PathString"),*R.HostClass);
            auto* StatSoft=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassPathToSoftClassRef"),23,-13);
            G.Link(StatPath->GetReturnValuePin(),StatSoft->FindPinChecked(TEXT("SoftClassPath")));
            auto* StatRes=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassReferenceToClass"),24,-13);
            G.Link(StatSoft->GetReturnValuePin(),StatRes->FindPinChecked(TEXT("SoftClass")));
            auto* StatEq=G.Call(UKismetMathLibrary::StaticClass(),TEXT("EqualEqual_ClassClass"),25,-14);
            G.Link(StatCls->GetReturnValuePin(),StatEq->FindPinChecked(TEXT("A")));
            G.Link(StatRes->GetReturnValuePin(),StatEq->FindPinChecked(TEXT("B")));
            auto* SelOk=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),26,-14);
            G.Default(SelOk,TEXT("A"),TEXT(":OK"));G.Default(SelOk,TEXT("B"),TEXT(":OTH"));
            G.Link(StatEq->GetReturnValuePin(),SelOk->FindPinChecked(TEXT("bPickA")));
            CodePin=SelOk->GetReturnValuePin();
        }
        auto* SelNil=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),26,-15);
        if(CodePin)G.Link(CodePin,SelNil->FindPinChecked(TEXT("A")));
        else G.Default(SelNil,TEXT("A"),TEXT(":OTH"));
        G.Default(SelNil,TEXT("B"),TEXT(":NIL"));
        G.Link(StatValid,SelNil->FindPinChecked(TEXT("bPickA")));
        auto* SelOff=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),26,-16);
        G.Default(SelOff,TEXT("A"),TEXT(":OFF"));
        G.Link(SelNil->GetReturnValuePin(),SelOff->FindPinChecked(TEXT("B")));
        G.Link(StatDis->GetReturnValuePin(),SelOff->FindPinChecked(TEXT("bPickA")));
        auto* SelPse=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),26,-17);
        G.Default(SelPse,TEXT("A"),TEXT(":PSE"));
        G.Link(SelOff->GetReturnValuePin(),SelPse->FindPinChecked(TEXT("B")));
        G.Link(IsPse,SelPse->FindPinChecked(TEXT("bPickA")));
        PPin Tags=G.Get(TEXT("SPLevels"),23,-10);int DX=24;
        for(auto* Add:{Tag,Number,Star,SelPse}){
            auto* Join=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),DX++,-10);
            G.Link(Tags,Join->FindPinChecked(TEXT("A")));G.Link(Add->GetReturnValuePin(),Join->FindPinChecked(TEXT("B")));Tags=Join->GetReturnValuePin();
        }
        G.Set(TagFlow,TEXT("SPLevels"),28,-9,Tags);
        for(const auto& Rule:R.Visibility){
            int Slot=Rule.Key;
            auto* Hidden=HiddenBy(G,Rule.Value,20,Index*4+1);
            for(int L=0;L<R.LODs;++L){
            int Y=Index*4;
            auto* Read=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("IsMaterialSectionShown"),20,Y,Mesh);
            G.Default(Read,TEXT("MaterialID"),*FString::FromInt(Slot));G.Default(Read,TEXT("LODIndex"),*FString::FromInt(L));
            auto* Needs=G.Branch(G.Run(Next(),Read),G.Math(TEXT("EqualEqual_BoolBool"),Read->GetReturnValuePin(),22,Y+1,Hidden),23,Y);
            auto* Write=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("ShowMaterialSection"),25,Y,Mesh);
            for(auto Name:{TEXT("MaterialID"),TEXT("SectionIndex")})G.Default(Write,Name,*FString::FromInt(Slot));
            G.Default(Write,TEXT("LODIndex"),*FString::FromInt(L));G.Link(G.Math(TEXT("Not_PreBool"),Hidden,24,Y+1),Write->FindPinChecked(TEXT("bShow")));
            auto* Done=G.Run(Needs->GetThenPin(),Write);Inc(G,Done,ChangedCount,27,Y);
        }
        }
        int Y=Index*4;
        auto* CountShown=G.Branch(Next(),ShowStats,19,Y);
        auto* Read=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("IsMaterialSectionShown"),20,Y,Mesh);
        if(R.First!=INDEX_NONE){G.Default(Read,TEXT("MaterialID"),*FString::FromInt(SPSettings().FirstBinding(R).Slots[0]));}
        else G.Default(Read,TEXT("MaterialID"),*FString::FromInt(R.ReferenceSlotIndex));
        G.Default(Read,TEXT("LODIndex"),TEXT("0"));
        auto* Shown=G.Branch(G.Run(CountShown->GetThenPin(),Read),Read->GetReturnValuePin(),22,Y);Inc(G,Shown->GetThenPin(),ShownCount,24,Y);
        }
    });
    // Report component counts and the first control's actual LOD0 state, not a promise about screen pixels.
    PPin Line=nullptr;int Col=8;
    auto Field=[&](const TCHAR* Caption,FName Key){
        auto* Conv=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Conv_IntToString"),Col,-12);
        G.Link(G.Get(Key,Col,-13),Conv->FindPinChecked(TEXT("InInt")));
        auto* Join=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col+1,-12);
        G.Default(Join,TEXT("A"),Caption);G.Link(Conv->GetReturnValuePin(),Join->FindPinChecked(TEXT("B")));
        if(!Line)Line=Join->GetReturnValuePin();else{
            auto* Concat=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col+2,-11);
            G.Link(Line,Concat->FindPinChecked(TEXT("A")));G.Link(Join->GetReturnValuePin(),Concat->FindPinChecked(TEXT("B")));Line=Concat->GetReturnValuePin();
        }Col+=3;
    };
    Field(TEXT("BODY  "),BodyCount);Field(TEXT("     ALT  "),AltCount);Field(TEXT("     COPY  "),CopyCount);Field(TEXT("     ON  "),ShownCount);Field(TEXT("     FIX  "),ChangedCount);
    auto* Prefix=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col,-12);
    G.Link(Line,Prefix->FindPinChecked(TEXT("A")));G.Default(Prefix,TEXT("B"),TEXT("\nLOD"));
    auto* Suffix=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col+1,-12);
    G.Link(Prefix->GetReturnValuePin(),Suffix->FindPinChecked(TEXT("A")));G.Link(G.Get(TEXT("SPLevels"),Col,-13),Suffix->FindPinChecked(TEXT("B")));
    Line=Suffix->GetReturnValuePin();Col+=2;
    auto* Footer=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col+1,-12);
    G.Link(Line,Footer->FindPinChecked(TEXT("A")));
    auto* SaveInfo=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),Col,-13);
    G.Default(SaveInfo,TEXT("A"),TEXT("   SAVE FAILED"));G.Default(SaveInfo,TEXT("B"),TEXT("   SAVE"));
    G.Link(G.Get(TEXT("bSPWriteError"),Col-1,-13),SaveInfo->FindPinChecked(TEXT("bPickA")));
    G.Link(SaveInfo->GetReturnValuePin(),Footer->FindPinChecked(TEXT("B")));
    Line=Footer->GetReturnValuePin();Col+=2;
    auto* Different=G.Call(UKismetStringLibrary::StaticClass(),TEXT("NotEqual_StrStr"),Col,-10);
    G.Link(Line,Different->FindPinChecked(TEXT("A")));G.Link(G.Get(TEXT("SPLine"),Col,-9),Different->FindPinChecked(TEXT("B")));
    auto* Report=G.Branch(All->GetThenPinGivenIndex(1),ShowStats,7,-11);
    auto* Either=G.Branch(Report->GetThenPin(),Different->GetReturnValuePin(),Col+1,-10);
    auto* Cache=G.Set(Either->GetThenPin(),TEXT("SPLine"),Col+2,-10,Line);
    auto* Convert=G.Call(UKismetTextLibrary::StaticClass(),TEXT("Conv_StringToText"),Col+3,-9);
    G.Link(G.Get(TEXT("SPLine"),Col+2,-9),Convert->FindPinChecked(TEXT("InString")));
    auto* Print=G.Call(UTextBlock::StaticClass(),TEXT("SetText"),Col+4,-10,G.Get(TEXT("SPMetrics"),Col+3,-11));
    G.Link(Convert->GetReturnValuePin(),Print->FindPinChecked(TEXT("InText")));G.Run(Cache,Print);
}

PPin ClearPartSearch(FPanelGraph& G,PPin In,int X,int Y){
    for(auto Name:{PartActors,PartTargets}){
        In=G.Run(In,G.Array(TEXT("Array_Clear"),G.Get(Name,X,Y+1),X+1,Y));++X;
    }
    return G.Set(In,NextPartScan,X+1,Y,nullptr,TEXT("0"));
}

PPin UpdatePartSearch(FPanelGraph& G,PPin In){
    auto* Work=G.Sequence(In,7,66);
    auto* Pending=G.Array(TEXT("Array_IsNotEmpty"),G.Get(PartActors,7,67),8,67);
    auto* Continue=G.Branch(Work->GetThenPinGivenIndex(0),Pending->GetReturnValuePin(),9,66);
    auto* Now=G.Call(UGameplayStatics::StaticClass(),TEXT("GetRealTimeSeconds"),9,69)->GetReturnValuePin();
    auto* Due=G.Branch(Continue->GetElsePin(),G.Math(TEXT("GreaterEqual_DoubleDouble"),Now,10,68,G.Get(NextPartScan,9,70)),11,68);
    auto* Delay=G.Set(Due->GetThenPin(),NextPartScan,12,68,G.Math(TEXT("Add_DoubleDouble"),Now,11,69,nullptr,(HasVisibilitySync()||HasMotion())?TEXT("0.55"):TEXT("2.0")));
    auto* Reset=G.Run(Delay,G.Array(TEXT("Array_Clear"),G.Get(PartTargets,12,69),13,68));
    Reset=G.Set(Reset,DirtyName,14,68,nullptr,TEXT("true"));
    auto* Find=G.Invoke(Continue->GetThenPin(),TEXT("SPFindParts"),15,66);
    G.Link(Reset,Find->GetOwningNode()->FindPinChecked(UEdGraphSchema_K2::PN_Execute));
    return Work->GetThenPinGivenIndex(1);
}

void UpdatePeers(FPanelGraph& G,PPin In,PPin Border){
    In=UpdatePartSearch(G,In);
    // Reused animation hosts report their component without taking ownership.
    // Consume the transient fields after resetting any expired search results.
    for(int J=0;J<SPSettings().Routes.Num();++J){
        auto* Drain=G.Sequence(In,5+J,76);
        auto* Value=G.Get(SPPeer(J),5+J,79);
        auto* Has=G.Branch(Drain->GetThenPinGivenIndex(0),G.Valid(Value,5+J,80),6+J,78);
        auto* Done=G.Invoke(Has->GetThenPin(),TEXT("SPReportPeer"),7+J,78);
        G.Link(Value,Done->GetOwningNode()->FindPinChecked(TEXT("Peer")));
        auto* Released=G.Set(Done,SPPeer(J),8+J,78);
        G.Link(Has->GetElsePin(),Released->GetOwningNode()->FindPinChecked(UEdGraphSchema_K2::PN_Execute));
        In=Drain->GetThenPinGivenIndex(1);
    }
    auto* Open=G.Call(UWidget::StaticClass(),TEXT("IsVisible"),12,55,Border)->GetReturnValuePin();
    auto* Refresh=G.Get(DirtyName,12,56);
    // Re-apply to known components when the game resets a section. Discovery
    // (pawns and their attachments) is separately throttled, never per frame.
    PPin Override=nullptr;int Row=60;
    // Even the first outfit hides the sections of all other choices.
    if(!SPSettings().HasOutfits() && !HasMotion() && !SPSettings().HasMorphs())for(const auto& C:SPSettings().Controls){
        PPin Used=G.Get(C.Hidden,8,Row);
        if(C.Palette())Used=G.Math(TEXT("Greater_IntInt"),Used,9,Row,nullptr,TEXT("0"));
        Override=Override?G.Math(TEXT("BooleanOR"),Override,10,Row,Used):Used;++Row;
    }
    auto* Due=G.Math(TEXT("GreaterEqual_IntInt"),G.Get(DelayName,15,55),16,55,nullptr,TEXT("11"));
    auto* Run=G.Sequence(In,14,54);Run->AddInputPin();
    auto* Scan=G.Branch(Run->GetThenPinGivenIndex(0),G.Math(TEXT("BooleanOR"),Refresh,17,55,Due),18,54);
    auto* Found=G.Invoke(Scan->GetThenPin(),ScanName,19,53);
    auto* Stored=G.Set(Found,PartTargets,20,53,G.Get(ListName,19,52));
    G.Set(Stored,DelayName,21,53,nullptr,TEXT("0"));
    auto* Skip=Inc(G,Scan->GetElsePin(),DelayName,20,55);
    // In a closed controller SPTargets is scratch only. The part cache is
    // also discarded on timeout, anchor loss, rebind and widget teardown.
    auto* Copy=Override?G.Branch(Skip,G.Math(TEXT("BooleanOR"),Open,21,56,Override),22,55)->GetThenPin():Skip;
    G.Set(Copy,ListName,23,55,G.Get(PartTargets,22,56));
    auto* Targets=G.Get(ListName,20,61);
    auto* Has=G.Branch(Run->GetThenPinGivenIndex(1),G.Array(TEXT("Array_IsNotEmpty"),Targets,17,61)->GetReturnValuePin(),18,60);
    auto* Done=G.Invoke(Has->GetThenPin(),ApplyName,18,58);
    G.Set(Done,DirtyName,19,58,nullptr,TEXT("false"));
    auto* Release=G.Branch(Run->GetThenPinGivenIndex(2),Open,20,59);
    G.Run(Release->GetElsePin(),G.Array(TEXT("Array_Clear"),Targets,21,60));
}
void InstallPeers(UWidgetBlueprint* BP){
    for(int J=0;J<SPSettings().Routes.Num();++J)AddVariable(BP,SPPeer(J),USkeletalMeshComponent::StaticClass());
    AddVariable(BP,DirtyName);AddVariable(BP,TEXT("bSPPendingOpen"));
    FEdGraphPinType Type;Type.PinCategory=UEdGraphSchema_K2::PC_Int;
    for(FName Name:TArray<FName>{DelayName,BodyCount,AltCount,CopyCount,ShownCount,ChangedCount,TEXT("SPPreferred"),TEXT("SPRemaining"),TEXT("SPBatch"),TEXT("SPActorI"),TEXT("SPHostI"),TEXT("SPIdle"),TEXT("SPMisses"),TEXT("SPCompI"),TEXT("SPPeerI")})
        FBlueprintEditorUtils::AddMemberVariable(BP,Name,Type);
    Type.PinCategory=UEdGraphSchema_K2::PC_String;FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPLine"),Type);
    FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPLevels"),Type);
    if(HasPeerWake() || HasVisibilitySync())InstallMotion(BP);
    Type.PinCategory=UEdGraphSchema_K2::PC_Object;Type.ContainerType=EPinContainerType::Array;
    Type.PinSubCategoryObject=UActorComponent::StaticClass();FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPComponents"),Type);
    Type.PinSubCategoryObject=USkeletalMeshComponent::StaticClass();FBlueprintEditorUtils::AddMemberVariable(BP,ListName,Type);
    Type.PinSubCategoryObject=AActor::StaticClass();FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPStageActors"),Type);
    auto AddTemporary=[&](FName Name){
        FBlueprintEditorUtils::AddMemberVariable(BP,Name,Type);
        BP->NewVariables[FBlueprintEditorUtils::FindNewVariableIndex(BP,Name)].PropertyFlags|=CPF_Transient;
    };
    AddTemporary(TEXT("SPAttachments"));
    Type.PinSubCategoryObject=USceneComponent::StaticClass();
    for(auto Name:{AttachParents,AttachChildren})AddTemporary(Name);
    {
        Type.PinSubCategoryObject=AActor::StaticClass();AddTemporary(PartActors);
        Type.PinSubCategoryObject=USkeletalMeshComponent::StaticClass();AddTemporary(PartTargets);
        Type=FEdGraphPinType();Type.PinCategory=UEdGraphSchema_K2::PC_Real;Type.PinSubCategory=UEdGraphSchema_K2::PC_Double;
        AddTemporary(NextPartScan);
        Type=FEdGraphPinType();Type.PinCategory=UEdGraphSchema_K2::PC_Int;
        AddTemporary(PartRemaining);
    }
    for(auto Fn:{ScanName,ApplyName,FName(TEXT("SPSeek"))}){
        auto* Entry=SPFunction(BP,Fn);
        FPanelGraph G(Entry->GetGraph());auto* Start=Entry->FindPinChecked(UEdGraphSchema_K2::PN_Then);
        if(Fn==ScanName)DiscoverPeers(G,Start);else if(Fn==ApplyName)ApplyPeers(G,Start);else SeekStage(G,Start,false);
    }
    {
        auto* Scan=SPFunction(BP,TEXT("SPFindParts"));
        FPanelGraph Lookup(Scan->GetGraph());
        SeekStage(Lookup,Scan->FindPinChecked(UEdGraphSchema_K2::PN_Then),true);
        auto* Report=SPFunction(BP,TEXT("SPReportPeer"));
        FEdGraphPinType PeerType;PeerType.PinCategory=UEdGraphSchema_K2::PC_Object;PeerType.PinSubCategoryObject=USkeletalMeshComponent::StaticClass();
        auto* Peer=Report->CreateUserDefinedPin(TEXT("Peer"),PeerType,EGPD_Output);
        FPanelGraph Accept(Report->GetGraph());
        auto* Valid=Accept.Branch(Report->FindPinChecked(UEdGraphSchema_K2::PN_Then),Accept.Valid(Peer,0,1),1,0);
        Remember(Accept,Valid->GetThenPin(),Peer,2,0,true);
    }
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}
