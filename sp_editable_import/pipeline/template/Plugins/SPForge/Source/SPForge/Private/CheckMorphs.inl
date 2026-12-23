// SPDX-License-Identifier: GPL-3.0-or-later
// Runs only inside the editor test world. Read back the generated K2 graph,
// real imported bone-driven shape data and real UMG controls.
const bool MorphCold=FParse::Param(*Params,TEXT("ReadBack"));
const int32 MorphResult=[&]()->int32{
    const auto& LocalRoute=Config.Routes[Config.Local];
    const FSkeletalMeshRenderData* RenderMesh=Mesh->GetResourceForRendering();
    SP_REQUIRE(RenderMesh && RenderMesh->LODRenderData.Num()>0,"morph render data available");
    const FReferenceSkeleton& MorphRef=Mesh->GetRefSkeleton();
    int32 MorphCount=0;
    for(const auto& M:Config.Morphs){
        if(M.Route!=Config.Local)continue;
        SP_REQUIRE(!M.Bones.IsEmpty(),"morph is bone-driven");
        SP_REQUIRE(Mesh->GetMorphTargets().IsEmpty(),"bone-driven morph mesh has 0 native MorphTargets");
        for(const auto& B:M.Bones){
            const int32 BIdx=MorphRef.FindBoneIndex(B.Bone);
            const int32 PIdx=MorphRef.FindBoneIndex(B.Parent);
            SP_REQUIRE(BIdx!=INDEX_NONE && PIdx!=INDEX_NONE && MorphRef.GetParentIndex(BIdx)==PIdx &&
                !B.ComponentDelta.ContainsNaN() && B.ComponentDelta.Size()>0.f,"morph bone hierarchy and delta valid");
        }
        UE_LOG(LogTemp,Display,TEXT("SP_MORPH_BONES asset=%s bones=%d"),*M.Name,M.Bones.Num());
        ++MorphCount;
    }
    SP_REQUIRE(MorphCount>0,"local morph plan has data");
    {
        auto MatchDefaults=[](const TArray<FSPMorphTest>& Tests,bool Invert)->bool{
            bool All=true;
            for(const auto& Test:Tests){
                if(Test.Choice!=INDEX_NONE && Test.Choice!=0){All=false;break;}
            }
            return All!=Invert;
        };
        for(const auto& M:Config.Morphs){
            if(M.Route!=Config.Local || M.Bones.IsEmpty())continue;
            float ExpectedInit=0.f;
            if(MatchDefaults(M.ConditionTests,M.ConditionInvert)){
                if(M.Mode==TEXT("FOLLOW"))ExpectedInit=MatchDefaults(M.FollowTests,M.Invert)?1.f:0.f;
                else{
                    ExpectedInit=Config.MorphControls[M.ControlGroup].Default;
                    if(M.GroupMode==TEXT("SEQUENCE"))ExpectedInit=FMath::Clamp(ExpectedInit*M.Count-M.Order,0.f,1.f);
                }
            }
            auto* Prop=FindFProperty<FNumericProperty>(Anim->GetClass(),M.EvalState);
            const float ActualInit=Prop?static_cast<float>(Prop->GetFloatingPointPropertyValue(Prop->ContainerPtrToValuePtr<void>(Anim))):-1.f;
            SP_REQUIRE(FMath::IsNearlyEqual(ActualInit,ExpectedInit,.002f),"bone-driven morph starts at compile-time InitialMorphEval before first tick");
        }
    }
    PumpWidget();
    auto* Widget=View();
    SP_REQUIRE(Widget && Widget->IsInViewport() && Widget->GetOwningPlayer()==PC,"morph panel bootstrapped");
    auto* BodyPanel=Cast<UBorder>(Widget->GetWidgetFromName(TEXT("CloakPanel")));
    SP_REQUIRE(BodyPanel,"morph panel border");
    auto Frame=[&](){
        Target->SetLastRenderTime(W->GetTimeSeconds());
        Widget->Tick(FGeometry(),1.f/60.f);
        Update();
    };
    for(int32 I=0;I<8;++I)Frame();
    auto TogglePanel=[&](){
        SimInput->SetTestKey(EKeys::LeftAlt,SPHasMod(Config.PanelKey,TEXT("Alt")));
        SimInput->SetTestKey(EKeys::LeftControl,SPHasMod(Config.PanelKey,TEXT("Ctrl")));
        SimInput->SetTestKey(EKeys::LeftShift,SPHasMod(Config.PanelKey,TEXT("Shift")));
        const FKey Key(*SPPhysical(Config.PanelKey));
        SimInput->SetTestKey(Key,true);Frame();SimInput->SetTestKey(Key,false);
        SimInput->SetTestKey(EKeys::LeftAlt,false);SimInput->SetTestKey(EKeys::LeftControl,false);
        SimInput->SetTestKey(EKeys::LeftShift,false);Frame();
    };
    auto CheckTests=[&](const TArray<FSPMorphTest>& Tests,bool Invert)->bool{
        bool All=true;
        for(const auto& Test:Tests){
            if(Test.Choice==INDEX_NONE){
                const auto* Prop=FindFProperty<FBoolProperty>(Widget->GetClass(),Test.State);
                if(!Prop || Prop->GetPropertyValue_InContainer(Widget)){All=false;break;}
            }else{
                const auto* Prop=FindFProperty<FIntProperty>(Widget->GetClass(),Test.State);
                if(!Prop || Prop->GetPropertyValue_InContainer(Widget)!=Test.Choice){All=false;break;}
            }
        }
        return All!=Invert;
    };
    auto Weight=[&](const FSPMorph& M)->float{
        auto* Prop=FindFProperty<FNumericProperty>(Anim->GetClass(),M.EvalState);
        return Prop?static_cast<float>(Prop->GetFloatingPointPropertyValue(Prop->ContainerPtrToValuePtr<void>(Anim))):-1.f;
    };
    auto CheckBoneTransforms=[&](const FSPMorph& M,float ExpectedEval)->bool{
        if(M.Bones.IsEmpty())return true;
        if(!Target->ActiveMorphTargets.IsEmpty()){
            UE_LOG(LogTemp,Error,TEXT("SP_MORPH_BONES ActiveMorphTargets non-empty (%d) on %s"),Target->ActiveMorphTargets.Num(),*M.Name);
            return false;
        }
        const auto& CS=Target->GetComponentSpaceTransforms();
        for(const auto& B:M.Bones){
            const int32 BIdx=MorphRef.FindBoneIndex(B.Bone);
            const int32 PIdx=MorphRef.FindBoneIndex(B.Parent);
            if(!CS.IsValidIndex(BIdx)||!CS.IsValidIndex(PIdx))return false;
            const FVector ActualOffset=CS[BIdx].GetTranslation()-CS[PIdx].GetTranslation();
            const FVector ExpectedOffset=B.ComponentDelta*ExpectedEval;
            if(!ActualOffset.Equals(ExpectedOffset,0.02)){
                UE_LOG(LogTemp,Error,TEXT("SP_MORPH_BONES offset mismatch %s eval=%.4f actual=%s expected=%s"),
                    *B.Bone.ToString(),ExpectedEval,*ActualOffset.ToString(),*ExpectedOffset.ToString());
                return false;
            }
        }
        return true;
    };
    auto Matches=[&](const FSPMorph& M,float Value){
        const bool Allowed=CheckTests(M.ConditionTests,M.ConditionInvert);
        if(M.Mode==TEXT("FOLLOW"))Value=CheckTests(M.FollowTests,M.Invert)?1.f:0.f;
        else if(M.GroupMode==TEXT("SEQUENCE"))Value=FMath::Clamp(Value*M.Count-M.Order,0.f,1.f);
        const float Expected=Allowed?Value:0.f;
        const float Actual=Weight(M);
        if(!FMath::IsNearlyEqual(Actual,Expected,.002f)){
            UE_LOG(LogTemp,Error,TEXT("SP_MORPH mismatch %s mode=%s actual=%f expected=%f allowed=%d"),
                *M.Name,*M.Mode,Actual,Expected,Allowed);
            return false;
        }
        return CheckBoneTransforms(M,Expected);
    };
    // Input-only virtual window: no native desktop window or OS pointer movement.
    auto& Slate=FSlateApplication::Get();
    auto User=Slate.GetCursorUser();
    // The commandlet uses only Slate's faux cursor, never the desktop mouse.
    Slate.UsePlatformCursorForCursorUser(false);
    auto TestWindow=SNew(SVirtualWindow).Size(FVector2D(1360,940));
    Slate.RegisterVirtualWindow(TestWindow);
    TestWindow->SetContent(Overlay);
    ON_SCOPE_EXIT {
        TestWindow->SetContent(SNullWidget::NullWidget);
        Slate.UnregisterVirtualWindow(TestWindow);
        Slate.UsePlatformCursorForCursorUser(true);
    };
    auto LayoutTracks=[&](){
        TestWindow->SlatePrepass(1.f);
        FSlateWindowElementList Elements(TestWindow);
        TestWindow->PaintWindow(FPlatformTime::Seconds(),1.f/60.f,Elements,FWidgetStyle(),true);
    };
    auto Slide=[&](const FSPMorphControl& Gp,USlider* Slider,float Goal){
        UButton* Track=Cast<UButton>(Widget->GetWidgetFromName(Gp.Track()));
        if(!Track || !Track->OnPressed.IsBound() || !Track->OnReleased.IsBound())return false;
        LayoutTracks();
        if(auto* Scroll=Cast<UScrollBox>(Widget->GetWidgetFromName(TEXT("SPShapeScroll"))))
            Scroll->ScrollWidgetIntoView(Track,false,EDescendantScrollDestination::Center);
        LayoutTracks();LayoutTracks();
        const FGeometry Geo=Track->GetTickSpaceGeometry();
        const FVector2D Dim=Geo.GetLocalSize();
        if(Dim.X<40. || Dim.Y<12.){
            UE_LOG(LogTemp,Error,TEXT("SP_DRAG invalid track geometry %s"),*Dim.ToString());
            return false;
        }
        auto At=[&](double V)->FVector2D{
            const FVector2D P=Geo.LocalToAbsolute(FVector2D(5.+V*(Dim.X-10.),Dim.Y*.5));
            return FVector2D(FMath::RoundToDouble(P.X),FMath::RoundToDouble(P.Y));
        };
        TSet<FKey> Held;Held.Add(EKeys::LeftMouseButton);
        TSet<FKey> Empty;
        const auto Cursor=FSlateApplication::CursorPointerIndex;
        const FVector2D Begin=At(.125);
        auto Hits=TestWindow->GetHittestGrid().GetBubblePath(Begin,0.f,false,User->GetUserIndex());
        FWidgetPath Path{MakeArrayView(Hits)};
        if(!Path.IsValid() || !Path.ContainsWidget(Track->GetCachedWidget().Get())){
            UE_LOG(LogTemp,Error,TEXT("SP_DRAG track not hit: %s at %s, hits=%d"),*Gp.Track().ToString(),*Begin.ToString(),Hits.Num());
            return false;
        }
        // Slate cursor coordinates are integer pixels. Compare to the actual pixel
        // selected, not an unreachable ideal fraction between two pixels.
        auto PixelValue=[&](const FVector2D& Pos){
            const FVector2D Coords=Geo.AbsoluteToLocal(Pos);
            return static_cast<float>(FMath::Clamp((Coords.X-5.)/(Dim.X-10.),0.,1.));
        };
        auto Pointer=[&](FVector2D Now,FVector2D Last,FKey Button,bool Down){
            FPointerEvent E(User->GetUserIndex(),Cursor,Now,Last,Down?Held:Empty,Button,0.f,FModifierKeysState());
            Slate.SetCursorPos(Now);
            return E;
        };
        if(!Slate.RoutePointerDownEvent(Path,Pointer(Begin,Begin,EKeys::LeftMouseButton,true)).IsEventHandled())return false;
        Frame();
        bool Ok=Track->IsPressed() && FMath::IsNearlyEqual(Slider->GetValue(),PixelValue(Begin),.0001f);
        UE_LOG(LogTemp,Display,TEXT("SP_DRAG press=%s x=%.2f width=%.2f expected=%.4f actual=%.4f pressed=%d"),
            *Gp.Track().ToString(),Begin.X,Dim.X,PixelValue(Begin),Slider->GetValue(),Track->IsPressed());
        FVector2D Prev=Begin;
        for(float V:{.65f,1.08f,-.08f,Goal}){
            const FVector2D Now=At(V);
            Slate.RoutePointerMoveEvent(Path,Pointer(Now,Prev,EKeys::Invalid,true),false);
            Frame();Frame();
            const float Expected=PixelValue(Now);
            const float Observed=Slider->GetValue();
            UE_LOG(LogTemp,Display,TEXT("SP_DRAG track=%s goal=%.4f actual=%.4f held=%d"),
                *Gp.Track().ToString(),Expected,Observed,Track->IsPressed());
            Ok &= Track->IsPressed() && FMath::IsNearlyEqual(Observed,Expected,.0001f);
            LayoutTracks();
            if(Gp.Mode==TEXT("MANUAL"))for(int32 K:Gp.Members){
                const auto& M=Config.Morphs[K];
                if(M.Route==Config.Local)Ok &= Matches(M,Observed);
            }
            Prev=Now;
        }
        Slate.RoutePointerUpEvent(Path,Pointer(Prev,Prev,EKeys::LeftMouseButton,false));
        Pointer(Begin,Prev,EKeys::Invalid,false);
        Frame();Frame();
        return Ok && !Track->IsPressed() && FMath::IsNearlyEqual(Slider->GetValue(),PixelValue(Prev),.0001f);
    };
    auto Play=[&](UCheckBox* Ctrl,bool Enabled){
        Ctrl->SetIsChecked(Enabled);Ctrl->OnCheckStateChanged.Broadcast(Enabled);Frame();Frame();
    };
    SP_REQUIRE(!BodyPanel->IsVisible(),"morph panel stays closed before first key");
    TogglePanel();
    SP_REQUIRE(BodyPanel->IsVisible(),"chosen keyboard shortcut opens morph panel");
    for(const auto& Group:Config.MorphControls){
        if(Group.Mode==TEXT("FOLLOW"))continue;
        auto* Slider=Cast<USlider>(Widget->GetWidgetFromName(Group.SliderWidget));
        SP_REQUIRE(Slider,"morph slider is bound");
        if(Group.Mode==TEXT("MANUAL")){
            if(MorphCold)SP_REQUIRE(FMath::IsNearlyEqual(Slider->GetValue(),.375f,.003f),"manual value restored after cold reload");
            SP_REQUIRE(Slide(Group,Slider,.375f),"manual pointer capture, continuous drag, clamp and release");
        }else{
            auto* Control=Cast<UCheckBox>(Widget->GetWidgetFromName(Group.PlayButton));
            SP_REQUIRE(Control,"animation play toggle is bound");
            if(MorphCold)SP_REQUIRE(FMath::IsNearlyEqual(Slider->GetValue(),.75f,.003f)&&!Control->IsChecked(),"speed and pause restore on cold reload");
            SP_REQUIRE(Slide(Group,Slider,.75f),"animation speed uses the actual pointer track");
            Play(Control,true);
            TogglePanel();
            SP_REQUIRE(!BodyPanel->IsVisible(),"animation panel collapsed");
            TMap<int32,float> Initial;
            for(int32 K:Group.Members)if(Config.Morphs[K].Route==Config.Local)Initial.Add(K,Weight(Config.Morphs[K]));
            bool Active=false,Changed=false;
            for(int32 I=0;I<90;++I){
                Frame();
                for(int32 K:Group.Members){
                    const auto& M=Config.Morphs[K];
                    if(M.Route!=Config.Local)continue;
                    const float V=Weight(M);
                    if(!FMath::IsFinite(V)||V<-.001f||V>1.001f)return 1;
                    if(!CheckTests(M.ConditionTests,M.ConditionInvert)){
                        if(!FMath::IsNearlyZero(V,.002f))return 1;
                        continue;
                    }
                    Active=true;
                    if(!FMath::IsNearlyEqual(V,Initial.FindRef(K),.01f))Changed=true;
                }
            }
            SP_REQUIRE(!Active||Changed,"morph animates without visible UI");
            TogglePanel();Play(Control,false);
            for(int32 K:Group.Members)if(Config.Morphs[K].Route==Config.Local)Initial[K]=Weight(Config.Morphs[K]);
            for(int32 I=0;I<12;++I)Frame();
            for(int32 K:Group.Members)if(Config.Morphs[K].Route==Config.Local)
                SP_REQUIRE(FMath::IsNearlyEqual(Initial[K],Weight(Config.Morphs[K]),.002f),"pause freezes morph value");
        }
    }
    auto VerifyLinks=[&](){
        for(const auto& M:Config.Morphs){
            if(M.Route!=Config.Local)continue;
            if(M.Mode==TEXT("FOLLOW")&&!Matches(M,0.f))return false;
            if(M.Mode==TEXT("MANUAL")){
                auto* Bar=Cast<USlider>(Widget->GetWidgetFromName(Config.MorphControls[M.ControlGroup].SliderWidget));
                if(!Bar || !FMath::IsNearlyEqual(Bar->GetValue(),.375f,.003f) || !Matches(M,Bar->GetValue()))return false;
            }
        }
        return true;
    };
    SP_REQUIRE(VerifyLinks(),"initial follow and outfit gating");
    for(const auto& Pair:LocalRoute.MorphControlStates){
        auto* Apply=Widget->FindFunction(TEXT("SPApply"));
        SP_REQUIRE(Apply,"morph linkage has SPApply");
        if(Pair.Value){
            const auto* Ctrl=Config.Controls.FindByPredicate([&](const FSPControl& C){return C.Hidden==Pair.Key;});
            auto* Prop=FindFProperty<FIntProperty>(Widget->GetClass(),Pair.Key);
            SP_REQUIRE(Ctrl && Prop,"outfit morph linkage uses actual panel selection");
            const int32 Saved=Prop->GetPropertyValue_InContainer(Widget);
            for(int32 Choice=0;Choice<Ctrl->Count();++Choice){
                Prop->SetPropertyValue_InContainer(Widget,Choice);Widget->ProcessEvent(Apply,nullptr);Frame();Frame();
                SP_REQUIRE(VerifyLinks(),"outfit linked target weight matches visible section");
            }
            Prop->SetPropertyValue_InContainer(Widget,Saved);Widget->ProcessEvent(Apply,nullptr);Frame();
        }else{
            auto* Prop=FindFProperty<FBoolProperty>(Widget->GetClass(),Pair.Key);
            SP_REQUIRE(Prop,"toggle morph linkage uses actual panel selection");
            const bool Saved=Prop->GetPropertyValue_InContainer(Widget);
            for(bool Hidden:{true,false}){
                Prop->SetPropertyValue_InContainer(Widget,Hidden);Widget->ProcessEvent(Apply,nullptr);Frame();Frame();
                SP_REQUIRE(VerifyLinks(),"toggle linked target weight matches visible section");
            }
            Prop->SetPropertyValue_InContainer(Widget,Saved);Widget->ProcessEvent(Apply,nullptr);Frame();
        }
    }
    if(BodyPanel->IsVisible())TogglePanel();
    const bool HasLocalBoneMorph=Config.Morphs.ContainsByPredicate([&](const FSPMorph& M){
        return M.Route==Config.Local && !M.Bones.IsEmpty();
    });
    if(!MorphCold && HasLocalBoneMorph){
        auto CheckPeerBones=[&](USkeletalMeshComponent* Comp,const FSPMorph& M,float ExpectedEval)->bool{
            if(M.Bones.IsEmpty())return true;
            if(!Comp->ActiveMorphTargets.IsEmpty())return false;
            const auto& CS=Comp->GetComponentSpaceTransforms();
            for(const auto& B:M.Bones){
                const int32 BIdx=MorphRef.FindBoneIndex(B.Bone);
                const int32 PIdx=MorphRef.FindBoneIndex(B.Parent);
                if(!CS.IsValidIndex(BIdx)||!CS.IsValidIndex(PIdx))return false;
                const FVector ActualOffset=CS[BIdx].GetTranslation()-CS[PIdx].GetTranslation();
                if(!ActualOffset.Equals(B.ComponentDelta*ExpectedEval,0.02))return false;
            }
            return true;
        };
        auto PeerEval=[&](UAnimInstance* PeerAnim,const FSPMorph& M)->float{
            if(!PeerAnim)return -1.f;
            auto* Prop=FindFProperty<FNumericProperty>(PeerAnim->GetClass(),M.EvalState);
            return Prop?static_cast<float>(Prop->GetFloatingPointPropertyValue(Prop->ContainerPtrToValuePtr<void>(PeerAnim))):-1.f;
        };
        auto* PeerAOwner=W->SpawnActor<APawn>();
        auto* PeerA=NewObject<USkeletalMeshComponent>(PeerAOwner);
        PeerA->SetSkeletalMeshAsset(Mesh);
        PeerA->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        PeerA->VisibilityBasedAnimTickOption=EVisibilityBasedAnimTickOption::OnlyTickMontagesAndRefreshBonesWhenPlayingMontages;
        PeerAOwner->SetRootComponent(PeerA);PeerA->RegisterComponent();
        PeerAOwner->SetActorHiddenInGame(false);PeerA->SetHiddenInGame(false);PeerA->SetVisibility(true);
        PeerA->SetComponentTickEnabled(true);PeerA->SetLastRenderTime(W->GetTimeSeconds());
        PeerA->SetDisablePostProcessBlueprint(true);

        auto* PeerBOwner=W->SpawnActor<AActor>();
        auto* PeerB=NewObject<USkeletalMeshComponent>(PeerBOwner);
        PeerB->SetDisablePostProcessBlueprint(true);
        PeerB->SetSkeletalMeshAsset(Mesh);
        PeerB->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        PeerB->VisibilityBasedAnimTickOption=EVisibilityBasedAnimTickOption::OnlyTickMontagesAndRefreshBonesWhenPlayingMontages;
        PeerBOwner->SetRootComponent(PeerB);PeerB->RegisterComponent();
        PeerBOwner->SetActorHiddenInGame(false);PeerB->SetHiddenInGame(false);PeerB->SetVisibility(true);
        PeerB->SetComponentTickEnabled(true);PeerB->SetLastRenderTime(W->GetTimeSeconds());
        SP_REQUIRE(PeerB->GetDisablePostProcessBlueprint(),
            "pre-disabled AActor peer starts with post-process disabled");

        auto* ProtOwner=W->SpawnActor<AActor>();
        auto* ProtectedPeer=NewObject<USkeletalMeshComponent>(ProtOwner);
        ProtectedPeer->SetDisablePostProcessBlueprint(true);
        ProtectedPeer->SetSkeletalMeshAsset(Mesh);
        ProtectedPeer->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        ProtectedPeer->bPauseAnims=true;
        ProtOwner->SetRootComponent(ProtectedPeer);ProtectedPeer->RegisterComponent();
        ProtOwner->SetActorHiddenInGame(false);ProtectedPeer->SetHiddenInGame(false);ProtectedPeer->SetVisibility(true);
        ProtectedPeer->SetLastRenderTime(W->GetTimeSeconds());

        auto StepPeers=[&](bool IncludeTarget){
            W->RealTimeSeconds+=1.f/60.f;
            if(IncludeTarget)Target->SetLastRenderTime(W->GetTimeSeconds());
            if(PeerA->IsVisible())PeerA->SetLastRenderTime(W->GetTimeSeconds());
            PeerB->SetLastRenderTime(W->GetTimeSeconds());
            Widget->Tick(FGeometry(),1.f/60.f);
            if(IncludeTarget)Update();
            if(PeerA->IsVisible()){PeerA->TickAnimation(1.f/60.f,false);PeerA->RefreshBoneTransforms();}
            PeerB->TickAnimation(1.f/60.f,false);PeerB->RefreshBoneTransforms();
        };
        for(int32 I=0;I<120 && (PeerA->GetDisablePostProcessBlueprint() || PeerB->GetDisablePostProcessBlueprint());++I)StepPeers(true);
        for(int32 I=0;I<8;++I)StepPeers(true);
        SP_REQUIRE(!PeerA->GetDisablePostProcessBlueprint() && PeerA->GetPostProcessInstance() &&
            PeerA->GetPostProcessInstance()->GetClass()==Host &&
            PeerA->VisibilityBasedAnimTickOption==EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones,
            "post-spawn disabled APawn peer recovers post-process and tick option");
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY PeerB state: disabled=%d pp=%s tickOpt=%d realTime=%.3f"),
            PeerB->GetDisablePostProcessBlueprint()?1:0,
            PeerB->GetPostProcessInstance()?*PeerB->GetPostProcessInstance()->GetClass()->GetName():TEXT("null"),
            static_cast<int32>(PeerB->VisibilityBasedAnimTickOption),
            W->GetRealTimeSeconds());
        SP_REQUIRE(!PeerB->GetDisablePostProcessBlueprint() && PeerB->GetPostProcessInstance() &&
            PeerB->GetPostProcessInstance()->GetClass()==Host &&
            PeerB->VisibilityBasedAnimTickOption==EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones,
            "pre-disabled AActor peer recovers post-process and tick option");
        SP_REQUIRE(ProtectedPeer->GetDisablePostProcessBlueprint() && ProtectedPeer->bPauseAnims,
            "paused protected peer remains disabled");
        for(const auto& M:Config.Morphs){
            if(M.Route!=Config.Local || M.Bones.IsEmpty() || M.Mode==TEXT("ANIMATED"))continue;
            const float Expected=Weight(M);
            SP_REQUIRE(CheckPeerBones(PeerA,M,Expected) && CheckPeerBones(PeerB,M,Expected),
                "recovered APawn and AActor peers match target morph bone transforms");
        }
        for(const auto& Group:Config.MorphControls){
            if(Group.Mode!=TEXT("ANIMATED"))continue;
            auto* Control=Cast<UCheckBox>(Widget->GetWidgetFromName(Group.PlayButton));
            if(!Control)continue;
            Play(Control,true);
            for(int32 I=0;I<20;++I)StepPeers(true);
            for(int32 K:Group.Members){
                const auto& M=Config.Morphs[K];
                if(M.Route!=Config.Local || M.Bones.IsEmpty() || !CheckTests(M.ConditionTests,M.ConditionInvert))continue;
                const float RefVal=Weight(M);
                SP_REQUIRE(FMath::IsNearlyEqual(PeerEval(PeerA->GetPostProcessInstance(),M),RefVal,.02f) &&
                    FMath::IsNearlyEqual(PeerEval(PeerB->GetPostProcessInstance(),M),RefVal,.02f),
                    "animated morph phase stays synchronized across peers");
            }
            Play(Control,false);
        }
        Target->SetVisibility(false);PeerA->SetVisibility(false);
        for(int32 I=0;I<240;++I)StepPeers(false);
        SP_REQUIRE(Widget->IsInViewport(),"WBP_Cloak stays alive in non-APawn AActor-only scene");
        for(const auto& M:Config.Morphs){
            if(M.Route!=Config.Local || M.Bones.IsEmpty() || M.Mode==TEXT("ANIMATED"))continue;
            const float Expected=PeerEval(PeerB->GetPostProcessInstance(),M);
            SP_REQUIRE(CheckPeerBones(PeerB,M,Expected),"AActor-only scene keeps morph bone transforms synchronized");
        }
        Target->SetVisibility(true);
        PeerA->UnregisterComponent();PeerAOwner->Destroy();
        PeerB->UnregisterComponent();PeerBOwner->Destroy();
        ProtectedPeer->UnregisterComponent();ProtOwner->Destroy();

        // Real PostProcessAnimInstance == nullptr (bDisablePostProcessBlueprint == false)
        // on a budgeted-tick AActor with a main Blueprint AnimInstance, plus NoTickNoAnimPeer guard.
        auto* NullBudgetOwner=W->SpawnActor<AActor>();
        auto* NullBudgetPeer=NewObject<USkeletalMeshComponent>(NullBudgetOwner);
        NullBudgetPeer->SetSkeletalMeshAsset(Mesh);
        NullBudgetPeer->SetAnimationMode(EAnimationMode::AnimationBlueprint);
        NullBudgetPeer->AnimClass=UAnimInstance::StaticClass();
        NullBudgetPeer->VisibilityBasedAnimTickOption=EVisibilityBasedAnimTickOption::OnlyTickMontagesAndRefreshBonesWhenPlayingMontages;
        NullBudgetOwner->SetRootComponent(NullBudgetPeer);NullBudgetPeer->RegisterComponent();
        NullBudgetOwner->SetActorHiddenInGame(false);NullBudgetPeer->SetHiddenInGame(false);NullBudgetPeer->SetVisibility(true);
        NullBudgetPeer->SetDisablePostProcessBlueprint(false);
        NullBudgetPeer->SetComponentTickEnabled(false);
        NullBudgetPeer->SetLastRenderTime(W->GetTimeSeconds());
        auto* PPField=FindFProperty<FObjectProperty>(USkeletalMeshComponent::StaticClass(),TEXT("PostProcessAnimInstance"));
        SP_REQUIRE(PPField,"USkeletalMeshComponent has PostProcessAnimInstance FObjectProperty");
        PPField->SetObjectPropertyValue_InContainer(NullBudgetPeer,nullptr);
        SP_REQUIRE(NullBudgetPeer->GetPostProcessInstance()==nullptr &&
            !NullBudgetPeer->GetDisablePostProcessBlueprint() &&
            !NullBudgetPeer->IsComponentTickEnabled() &&
            NullBudgetPeer->GetAnimInstance()!=nullptr &&
            NullBudgetPeer->GetAnimationMode()==EAnimationMode::AnimationBlueprint,
            "NullBudgetPeer starts with null PostProcessAnimInstance, bDisablePostProcessBlueprint=false, tick disabled, and main AnimInstance");

        auto* NoTickNoAnimOwner=W->SpawnActor<AActor>();
        auto* NoTickNoAnimPeer=NewObject<USkeletalMeshComponent>(NoTickNoAnimOwner);
        NoTickNoAnimPeer->SetSkeletalMeshAsset(Mesh);
        NoTickNoAnimPeer->SetAnimationMode(EAnimationMode::AnimationBlueprint);
        NoTickNoAnimPeer->AnimClass=nullptr;
        NoTickNoAnimOwner->SetRootComponent(NoTickNoAnimPeer);NoTickNoAnimPeer->RegisterComponent();
        NoTickNoAnimOwner->SetActorHiddenInGame(false);NoTickNoAnimPeer->SetHiddenInGame(false);NoTickNoAnimPeer->SetVisibility(true);
        NoTickNoAnimPeer->SetDisablePostProcessBlueprint(true);
        NoTickNoAnimPeer->SetComponentTickEnabled(false);
        NoTickNoAnimPeer->SetLastRenderTime(W->GetTimeSeconds());
        SP_REQUIRE(!NoTickNoAnimPeer->IsComponentTickEnabled() &&
            NoTickNoAnimPeer->GetAnimInstance()==nullptr &&
            NoTickNoAnimPeer->GetDisablePostProcessBlueprint(),
            "NoTickNoAnimPeer starts with tick disabled, null AnimInstance, and post-process disabled");

        for(int32 I=0;I<120 && !NullBudgetPeer->GetPostProcessInstance();++I){
            W->RealTimeSeconds+=1.f/60.f;
            Target->SetLastRenderTime(W->GetTimeSeconds());
            NullBudgetPeer->SetLastRenderTime(W->GetTimeSeconds());
            Widget->Tick(FGeometry(),1.f/60.f);
            Update();
        }
        for(int32 I=0;I<8;++I){
            W->RealTimeSeconds+=1.f/60.f;
            Target->SetLastRenderTime(W->GetTimeSeconds());
            NullBudgetPeer->SetLastRenderTime(W->GetTimeSeconds());
            Widget->Tick(FGeometry(),1.f/60.f);
            Update();
            NullBudgetPeer->TickAnimation(1.f/60.f,false);
            NullBudgetPeer->RefreshBoneTransforms();
        }
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY NullBudgetPeer state: disabled=%d pp=%s tick=%d anim=%s tickOpt=%d"),
            NullBudgetPeer->GetDisablePostProcessBlueprint()?1:0,
            NullBudgetPeer->GetPostProcessInstance()?*NullBudgetPeer->GetPostProcessInstance()->GetClass()->GetName():TEXT("null"),
            NullBudgetPeer->IsComponentTickEnabled()?1:0,
            NullBudgetPeer->GetAnimInstance()?*NullBudgetPeer->GetAnimInstance()->GetClass()->GetName():TEXT("null"),
            static_cast<int32>(NullBudgetPeer->VisibilityBasedAnimTickOption));
        SP_REQUIRE(NullBudgetPeer->GetPostProcessInstance()!=nullptr &&
            NullBudgetPeer->GetPostProcessInstance()->GetClass()==Host &&
            !NullBudgetPeer->GetDisablePostProcessBlueprint() &&
            NullBudgetPeer->VisibilityBasedAnimTickOption==EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones,
            "NullBudgetPeer instantiates ABP_CloakHost_C from nullptr under throttled tick");
        for(const auto& M:Config.Morphs){
            if(M.Route!=Config.Local || M.Bones.IsEmpty() || M.Mode==TEXT("ANIMATED"))continue;
            const float Expected=Weight(M);
            SP_REQUIRE(CheckPeerBones(NullBudgetPeer,M,Expected),
                "NullBudgetPeer morph bone transforms match target after nullptr instantiation");
        }
        SP_REQUIRE(NoTickNoAnimPeer->GetDisablePostProcessBlueprint() &&
            !NoTickNoAnimPeer->IsComponentTickEnabled() &&
            NoTickNoAnimPeer->GetAnimInstance()==nullptr,
            "NoTickNoAnimPeer stays disabled (TeamPreview/NoTick protection intact)");
        TogglePanel();
        for(int32 I=0;I<4;++I){
            W->RealTimeSeconds+=1.f/60.f;
            Target->SetLastRenderTime(W->GetTimeSeconds());
            NullBudgetPeer->SetLastRenderTime(W->GetTimeSeconds());
            Widget->Tick(FGeometry(),1.f/60.f);
            Update();
        }
        if(auto* Metrics=Cast<UTextBlock>(Widget->GetWidgetFromName(TEXT("SPMetrics")))){
            const FString MetricsText=Metrics->GetText().ToString();
            UE_LOG(LogTemp,Display,TEXT("SP_VERIFY MORPH METRICS %s"),*MetricsText);
            SP_REQUIRE(MetricsText.Contains(TEXT(":OK")) && MetricsText.Contains(TEXT(":OFF")),
                "SPLevels reports :OK for active/recovered hosts and :OFF for protected disabled peer");
        }
        TogglePanel();
        NullBudgetPeer->UnregisterComponent();NullBudgetOwner->Destroy();
        NoTickNoAnimPeer->UnregisterComponent();NoTickNoAnimOwner->Destroy();
    }
    for(int32 I=0;I<60;++I)Frame();
    if(!MorphCold && HasLocalBoneMorph){
        Widget->RemoveFromParent();
        SP_REQUIRE(!Widget->IsInViewport() && Overlay->GetChildren()->Num()==0,
            "WBP_Cloak unloaded before delayed SPWakeHost watchdog test");
        constexpr float Dt=1.f/60.f;
        auto* StandaloneOwner=W->SpawnActor<AActor>();
        auto* StandalonePeer=NewObject<USkeletalMeshComponent>(StandaloneOwner);
        StandalonePeer->SetSkeletalMeshAsset(Mesh);
        StandalonePeer->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        StandalonePeer->VisibilityBasedAnimTickOption=EVisibilityBasedAnimTickOption::OnlyTickMontagesAndRefreshBonesWhenPlayingMontages;
        StandalonePeer->bPauseAnims=true;
        StandaloneOwner->SetRootComponent(StandalonePeer);StandalonePeer->RegisterComponent();
        StandaloneOwner->SetActorHiddenInGame(false);StandalonePeer->SetHiddenInGame(false);StandalonePeer->SetVisibility(true);
        StandalonePeer->SetComponentTickEnabled(true);StandalonePeer->SetLastRenderTime(W->GetTimeSeconds());
        StandalonePeer->SetDisablePostProcessBlueprint(true);

        auto* FrozenOwner=W->SpawnActor<AActor>();
        auto* FrozenPeer=NewObject<USkeletalMeshComponent>(FrozenOwner);
        FrozenPeer->SetSkeletalMeshAsset(Mesh);
        FrozenPeer->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        FrozenPeer->bPauseAnims=true;
        FrozenOwner->SetRootComponent(FrozenPeer);FrozenPeer->RegisterComponent();
        FrozenOwner->SetActorHiddenInGame(false);FrozenPeer->SetHiddenInGame(false);FrozenPeer->SetVisibility(true);
        FrozenPeer->SetComponentTickEnabled(true);FrozenPeer->SetLastRenderTime(W->GetTimeSeconds());
        FrozenPeer->SetDisablePostProcessBlueprint(true);

        for(int32 I=0;I<210;++I){
            ++GFrameCounter;
            W->RealTimeSeconds+=Dt;
            W->GetTimerManager().Tick(Dt);
        }
        SP_REQUIRE(StandalonePeer->GetDisablePostProcessBlueprint() && FrozenPeer->GetDisablePostProcessBlueprint(),
            "pooled paused peers stay disabled during >3s wait");
        StandalonePeer->bPauseAnims=false;
        for(int32 I=0;I<60 && StandalonePeer->GetDisablePostProcessBlueprint();++I){
            ++GFrameCounter;
            W->RealTimeSeconds+=Dt;
            W->GetTimerManager().Tick(Dt);
        }
        SP_REQUIRE(!StandalonePeer->GetDisablePostProcessBlueprint() && StandalonePeer->GetPostProcessInstance() &&
            StandalonePeer->GetPostProcessInstance()->GetClass()==Host &&
            StandalonePeer->VisibilityBasedAnimTickOption==EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones,
            "SPWakeHost wakes unpaused standalone peer after >3s with no WBP_Cloak");
        SP_REQUIRE(FrozenPeer->GetDisablePostProcessBlueprint() && FrozenPeer->bPauseAnims,
            "paused protected peer stays disabled during SPWakeHost watchdog");
        StandalonePeer->SetDisablePostProcessBlueprint(true);
        SP_REQUIRE(StandalonePeer->GetDisablePostProcessBlueprint(),
            "standalone peer re-disabled after >3.5s");
        for(int32 I=0;I<60 && StandalonePeer->GetDisablePostProcessBlueprint();++I){
            ++GFrameCounter;
            W->RealTimeSeconds+=Dt;
            W->GetTimerManager().Tick(Dt);
        }
        SP_REQUIRE(!StandalonePeer->GetDisablePostProcessBlueprint() && StandalonePeer->GetPostProcessInstance() &&
            StandalonePeer->GetPostProcessInstance()->GetClass()==Host,
            "SPWakeHost recovers late re-disable after >3.5s with no WBP_Cloak");
        SP_REQUIRE(FrozenPeer->GetDisablePostProcessBlueprint() && FrozenPeer->bPauseAnims,
            "paused protected peer stays disabled after late SPWakeHost recovery");
        StandalonePeer->UnregisterComponent();StandaloneOwner->Destroy();
        FrozenPeer->UnregisterComponent();FrozenOwner->Destroy();
    }
    if(MorphCold)UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COLD DONE"));
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY MORPH DONE targets=%d groups=%d"),MorphCount,Config.MorphControls.Num());
    return 0;
}();
if(auto* Widget=View())Widget->RemoveFromParent();
CleanupWorld();
if(!MorphResult)UE_LOG(LogTemp,Display,TEXT("SP_VERIFY DONE"));
return MorphResult;
