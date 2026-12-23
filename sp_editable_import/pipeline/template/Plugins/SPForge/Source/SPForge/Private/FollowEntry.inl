// The follower is only a bootstrap. The existing UMG controller owns input,
// persistence, peer discovery and all changes to the resolved body.
PPin ResolveFollowTarget(UEdGraph* Graph,PPin Component,PPin& Body){
    FPanelGraph G(Graph);
    const auto& Route=SPSettings().Routes[SPSettings().Local];
    const FName Bound(TEXT("SPFollowBody")),Components(TEXT("SPFollowComponents"));
    const TCHAR* Probe=TEXT("SPProbeBody");
    auto Event=[&](FName Name,int Row){
        FGraphNodeCreator<UK2Node_Event> Create(*Graph);
        auto* N=Create.CreateNode(false);N->NodePosY=Row*200;
        N->EventReference.SetExternalMember(Name,UAnimInstance::StaticClass());
        N->bOverrideFunction=true;Create.Finalize();
        N->SetEnabledState(ENodeEnabledState::Enabled);
        return N->GetThenPin();
    };
    FGraphNodeCreator<UK2Node_Self> SelfCreator(*Graph);
    auto* Self=SelfCreator.CreateNode(false);SelfCreator.Finalize();
    auto* Me=Self->FindPinChecked(UEdGraphSchema_K2::PN_Self,EGPD_Output);
    // Both events set the same object/function timer. Followers with a pose
    // leader may never receive an animation update after initialization.
    auto* Timer=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("K2_SetTimer"),2,-32);
    G.Link(Event(TEXT("BlueprintInitializeAnimation"),-32),Timer->GetExecPin());
    G.Link(Event(TEXT("BlueprintBeginPlay"),-30),Timer->GetExecPin());
    G.Link(Me,Timer->FindPinChecked(TEXT("Object")));
    G.Default(Timer,TEXT("FunctionName"),Probe);G.Default(Timer,TEXT("Time"),TEXT("0.055"));
    G.Default(Timer,TEXT("bLooping"),TEXT("true"));G.Default(Timer,TEXT("bMaxOncePerFrame"),TEXT("true"));
    FGraphNodeCreator<UK2Node_CustomEvent> Callback(*Graph);
    auto* Tick=Callback.CreateNode(false);Tick->CustomFunctionName=Probe;Callback.Finalize();
    auto* Reset=G.Set(Tick->GetThenPin(),Bound,1,-25);
    Body=G.Get(Bound,15,-17);
    auto* Valid=G.Branch(Reset,G.Valid(Component,1,-23),2,-25);
    auto* Current=G.Call(USkeletalMeshComponent::StaticClass(),TEXT("GetPostProcessInstance"),3,-23,Component);
    auto* Active=G.Branch(Valid->GetThenPin(),G.Math(TEXT("EqualEqual_ObjectObject"),Current->GetReturnValuePin(),4,-23,Me),5,-25);
    auto* Clear=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("K2_ClearTimer"),6,-31);
    G.Link(Valid->GetElsePin(),Clear->GetExecPin());G.Link(Active->GetElsePin(),Clear->GetExecPin());
    G.Link(Me,Clear->FindPinChecked(TEXT("Object")));G.Default(Clear,TEXT("FunctionName"),Probe);
    auto* Cleared=G.Set(G.Run(Clear->GetThenPin(),G.Array(TEXT("Array_Clear"),G.Get(Components,7,-32),8,-31)),TEXT("SPView"),9,-31);
    G.Set(Cleared,TEXT("bSPFollowInitTried"),10,-31,nullptr,TEXT("false"));
    auto* Steps=G.Sequence(Active->GetThenPin(),6,-25);Steps->AddInputPin();
    auto Consider=[&](PPin In,PPin Candidate,int X,int Y){
        auto* As=G.AsMesh(In,Candidate,X,Y);
        auto* Mesh=As->GetCastResultPin();
        auto* Asset=G.Call(USkeletalMeshComponent::StaticClass(),TEXT("GetSkeletalMeshAsset"),X+1,Y+1,Mesh);
        auto* Name=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("GetObjectName"),X+2,Y+1);
        G.Link(Asset->GetReturnValuePin(),Name->FindPinChecked(TEXT("Object")));
        PPin Allowed=nullptr;int I=0;
        for(const auto& Peer:Route.Peers){
            auto* Hit=G.Call(UKismetStringLibrary::StaticClass(),TEXT("EqualEqual_StrStr"),X+3,Y+2+I);
            G.Link(Name->GetReturnValuePin(),Hit->FindPinChecked(TEXT("A")));
            G.Default(Hit,TEXT("B"),*FPackageName::GetShortName(Peer));
            Allowed=Allowed?G.Math(TEXT("BooleanOR"),Allowed,X+4,Y+2+I,Hit->GetReturnValuePin()):Hit->GetReturnValuePin();
            ++I;
        }
        auto* Named=G.Branch(As->GetValidCastPin(),Allowed,X+5,Y);
        auto* Exact=G.Branch(Named->GetThenPin(),G.SameSlots(Mesh,Route.SlotNames,X+6,Y+2),X+9,Y);
        auto* EligibleBody=G.Branch(Exact->GetThenPin(),MatchesRoute(G,Mesh,Route,X+10,Y+2),X+16,Y);
        G.Set(EligibleBody->GetThenPin(),Bound,X+17,Y,Mesh);
    };
    auto* Leader=G.Read(Component,USkinnedMeshComponent::StaticClass(),TEXT("LeaderPoseComponent"),7,-24);
    auto* Linked=G.Branch(Steps->GetThenPinGivenIndex(0),G.Valid(Leader,8,-24),9,-25);
    Consider(Linked->GetThenPin(),Leader,10,-25);
    // Do not search the world for a body. With no matching leader only
    // components belonging to this accessory's actor are possible anchors.
    auto* Missing=G.Branch(Steps->GetThenPinGivenIndex(1),G.Valid(Body,7,4),8,4);
    auto* Owner=G.Call(UActorComponent::StaticClass(),TEXT("GetOwner"),9,5,Component)->GetReturnValuePin();
    auto* HasOwner=G.Branch(Missing->GetElsePin(),G.Valid(Owner,10,5),11,4);
    auto* Find=G.Call(AActor::StaticClass(),TEXT("K2_GetComponentsByClass"),12,5,Owner);
    GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Find->FindPinChecked(TEXT("ComponentClass")),USkeletalMeshComponent::StaticClass());
    auto* Search=G.Sequence(G.Set(HasOwner->GetThenPin(),Components,13,4,Find->GetReturnValuePin()),14,4);
    auto* List=G.Get(Components,15,5);
    EachPeer(G,Search->GetThenPinGivenIndex(0),List,TEXT("SPFollowIndex"),16,4,[&](PPin In,PPin Item){
        auto* Unbound=G.Branch(In,G.Valid(Body,21,5),22,4);
        Consider(Unbound->GetElsePin(),Item,23,4);
    });
    G.Run(Search->GetThenPinGivenIndex(1),G.Array(TEXT("Array_Clear"),List,16,1));
    auto* Ready=G.Branch(Steps->GetThenPinGivenIndex(2),G.Valid(Body,7,31),8,31);
    PPin ReadyFlow=Ready->GetThenPin();
    auto* SK=USkeletalMeshComponent::StaticClass();
    auto* Post=G.Call(SK,TEXT("GetPostProcessInstance"),9,32,Body);
    if(Post->GetExecPin())ReadyFlow=G.Run(ReadyFlow,Post);
    auto* Anim=Post->GetReturnValuePin();
    auto* DisabledCall=G.Call(SK,TEXT("GetDisablePostProcessBlueprint"),9,34,Body);
    if(DisabledCall->GetExecPin())ReadyFlow=G.Run(ReadyFlow,DisabledCall);
    auto* Disabled=DisabledCall->GetReturnValuePin();
    auto* HasPost=G.Valid(Anim,10,32);
    auto* Type=G.Call(UGameplayStatics::StaticClass(),TEXT("GetObjectClass"),12,34);
    G.Link(Anim,Type->FindPinChecked(TEXT("Object")));
    auto* Path=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("MakeSoftClassPath"),11,36);
    G.Default(Path,TEXT("PathString"),*Route.HostClass);
    auto* Soft=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassPathToSoftClassRef"),12,36);
    G.Link(Path->GetReturnValuePin(),Soft->FindPinChecked(TEXT("SoftClassPath")));
    auto* Resolve=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassReferenceToClass"),13,36);
    G.Link(Soft->GetReturnValuePin(),Resolve->FindPinChecked(TEXT("SoftClass")));
    auto* IsPrimary=G.Call(UKismetMathLibrary::StaticClass(),TEXT("EqualEqual_ClassClass"),14,34);
    G.Link(Type->GetReturnValuePin(),IsPrimary->FindPinChecked(TEXT("A")));
    G.Link(Resolve->GetReturnValuePin(),IsPrimary->FindPinChecked(TEXT("B")));
    auto* ActivePrimary=G.Math(TEXT("BooleanAND"),HasPost,14,32,IsPrimary->GetReturnValuePin());
    auto* YieldPrimary=G.Math(TEXT("BooleanAND"),ActivePrimary,15,32,G.Math(TEXT("Not_PreBool"),Disabled,14,35));
    auto* Primary=G.Branch(ReadyFlow,YieldPrimary,15,31);
    auto* Release=G.Set(Primary->GetThenPin(),Bound,16,30);
    G.Link(Ready->GetElsePin(),Release->GetOwningNode()->FindPinChecked(UEdGraphSchema_K2::PN_Execute));
    G.Set(Release,TEXT("SPView"),17,30);
    auto* Begin=G.Sequence(Primary->GetElsePin(),16,35);
    auto* ShouldWake=G.Math(TEXT("BooleanOR"),G.Math(TEXT("BooleanAND"),ActivePrimary,14,38,Disabled),15,38,G.Math(TEXT("Not_PreBool"),HasPost,13,38));
    PPin WakeFlow=G.Branch(Begin->GetThenPinGivenIndex(0),ShouldWake,17,38)->GetThenPin();
    auto* TickEnabled=G.Call(UActorComponent::StaticClass(),TEXT("IsComponentTickEnabled"),17,40,Body);
    if(TickEnabled->GetExecPin())WakeFlow=G.Run(WakeFlow,TickEnabled);
    auto* MainAnim=G.Call(SK,TEXT("GetAnimInstance"),17,41,Body);
    if(MainAnim->GetExecPin())WakeFlow=G.Run(WakeFlow,MainAnim);
    auto* AnimMode=G.Call(SK,TEXT("GetAnimationMode"),17,42,Body);
    auto* IsAnimBP=G.Math(TEXT("EqualEqual_ByteByte"),AnimMode->GetReturnValuePin(),18,42,nullptr,TEXT("0"));
    auto* HasBPAnim=G.Math(TEXT("BooleanAND"),G.Valid(MainAnim->GetReturnValuePin(),18,41),19,41,IsAnimBP);
    auto* TickOrAnim=G.Math(TEXT("BooleanOR"),TickEnabled->GetReturnValuePin(),19,40,HasBPAnim);
    WakeFlow=G.Branch(WakeFlow,TickOrAnim,18,38)->GetThenPin();
    WakeFlow=G.Branch(WakeFlow,G.Read(Body,SK,TEXT("bPauseAnims"),18,40),19,38)->GetElsePin();
    WakeFlow=G.Branch(WakeFlow,G.Read(Body,SK,TEXT("bNoSkeletonUpdate"),19,40),20,38)->GetElsePin();
    WakeFlow=G.Branch(WakeFlow,G.Valid(G.Read(Body,USkinnedMeshComponent::StaticClass(),TEXT("LeaderPoseComponent"),20,40),21,40),21,38)->GetElsePin();
    auto* NeedInit=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("SetBoolPropertyByName"),22,36);
    G.Link(Body,NeedInit->FindPinChecked(TEXT("Object")));
    G.Default(NeedInit,TEXT("PropertyName"),TEXT("bNeedInitPostProcessAnimInstance"));
    G.Default(NeedInit,TEXT("Value"),TEXT("true"));
    WakeFlow=G.Run(WakeFlow,NeedInit);
    auto* Enable=G.Call(SK,TEXT("SetDisablePostProcessBlueprint"),22,38,Body);
    G.Default(Enable,TEXT("bInDisablePostProcess"),TEXT("false"));
    WakeFlow=G.Run(WakeFlow,Enable);
    if(HasMotion()){
        WakeFlow=PromoteAnimTick(G,WakeFlow,Body,TickEnabled->GetReturnValuePin(),HasBPAnim,23,36);
    }
    auto* CurPP=G.Call(SK,TEXT("GetPostProcessInstance"),24,40,Body);
    if(CurPP->GetExecPin())WakeFlow=G.Run(WakeFlow,CurPP);
    auto* StillNull=G.Math(TEXT("Not_PreBool"),G.Valid(CurPP->GetReturnValuePin(),25,40),26,40);
    auto* NotTried=G.Math(TEXT("Not_PreBool"),G.Get(TEXT("bSPFollowInitTried"),25,42),26,42);
    auto* NeedSpawn=G.Math(TEXT("BooleanAND"),G.Math(TEXT("BooleanAND"),StillNull,27,40,IsAnimBP),27,38,NotTried);
    auto* SpawnBranch=G.Branch(WakeFlow,NeedSpawn,28,38);
    auto* MarkTried=G.Set(SpawnBranch->GetThenPin(),TEXT("bSPFollowInitTried"),29,38,nullptr,TEXT("true"));
    auto* Reinit=G.Call(SK,TEXT("SetAnimationMode"),30,38,Body);
    G.Default(Reinit,TEXT("InAnimationMode"),TEXT("AnimationBlueprint"));
    G.Default(Reinit,TEXT("bForceInitAnimScriptInstance"),TEXT("true"));
    G.Run(MarkTried,Reinit);
    return Begin->GetThenPinGivenIndex(1);
}
